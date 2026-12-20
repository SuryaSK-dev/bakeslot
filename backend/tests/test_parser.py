"""Tests for the free rule-based English/Hinglish order parser and POST /parse-order."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from bakeslot.models import IST
from bakeslot.parser import parse_order_text
from bakeslot.parser_handler import lambda_handler as parser_handler

NOW = datetime(2026, 12, 18, 6, 46, tzinfo=IST)
PASSCODE = "secret-123"


def ist(year: int, month: int, day: int, hour: int, minute: int) -> str:
    return datetime(year, month, day, hour, minute, tzinfo=IST).isoformat()


# 44 realistic English, Hinglish, customisation, ambiguous, and invalid messages.
PARSER_CASES: list[tuple[str, dict[str, Any]]] = [
    # --- Complete valid English & Hinglish orders ---
    (
        "kal shaam 6 baje chocolate cake, eggless",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": "eggless",
            "missing": [],
        },
    ),
    (
        "tomorrow 7pm red velvet",
        {
            "product": "red velvet cake",
            "due": ist(2026, 12, 19, 19, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "aaj shaam 5:30 baje vanilla cake, happy birthday Diya",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 18, 17, 30),
            "customisation": "happy birthday Diya",
            "missing": [],
        },
    ),
    (
        "parso subah 10 baje choco cake less sugar",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 20, 10, 0),
            "customisation": "less sugar",
            "missing": [],
        },
    ),
    (
        "today 8pm chocolate cake please",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 18, 20, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "tomorrow morning 10:30am classic cake, no nuts",
        {
            "product": "cake",
            "due": ist(2026, 12, 19, 10, 30),
            "customisation": "no nuts",
            "missing": [],
        },
    ),
    (
        "24 dec 6pm red velvet cake",
        {
            "product": "red velvet cake",
            "due": ist(2026, 12, 24, 18, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "december 25, 2026 4:15 pm chocolate cake, merry xmas",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 25, 16, 15),
            "customisation": "merry xmas",
            "missing": [],
        },
    ),
    (
        "2026-12-26 15:00 vanilla cake 1 kg eggless",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 26, 15, 0),
            "customisation": "1 kg eggless",
            "missing": [],
        },
    ),
    (
        "24/12 shaam 7 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 24, 19, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "24 ko shaam 6 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 24, 18, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "day after tomorrow 12 pm plain cake",
        {
            "product": "cake",
            "due": ist(2026, 12, 20, 12, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal raat 8:30 baje red velvet, heart shape",
        {
            "product": "red velvet cake",
            "due": ist(2026, 12, 19, 20, 30),
            "customisation": "heart shape",
            "missing": [],
        },
    ),
    (
        "aaj dopahar 2 baje vanilla, sugar free",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 18, 14, 0),
            "customisation": "sugar free",
            "missing": [],
        },
    ),
    (
        "5 jan 4pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2027, 1, 5, 16, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal sadhe 6 shaam choco cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 30),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "tomorrow 18:45 vanilla cake with choco chips",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 19, 18, 45),
            "customisation": "choco chips",
            "missing": [],
        },
    ),
    (
        "narso subah 11 baje cake, photo print",
        {
            "product": "cake",
            "due": ist(2026, 12, 21, 11, 0),
            "customisation": "photo print",
            "missing": [],
        },
    ),
    (
        "tmrw 11 am chocolate, dark ganache",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 11, 0),
            "customisation": "dark ganache",
            "missing": [],
        },
    ),
    (
        "28th dec evening 6 chocolate cake, eggless no fondant",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 28, 18, 0),
            "customisation": "eggless no fondant",
            "missing": [],
        },
    ),
    # --- Missing product ---
    (
        "aaj raat 8 baje",
        {
            "product": None,
            "due": ist(2026, 12, 18, 20, 0),
            "customisation": None,
            "missing": ["product"],
        },
    ),
    (
        "parso subah 10",
        {
            "product": None,
            "due": ist(2026, 12, 20, 10, 0),
            "customisation": None,
            "missing": ["product"],
        },
    ),
    (
        "tomorrow 6pm mango pastry eggless",
        {
            "product": None,
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": "mango pastry eggless",
            "missing": ["product"],
        },
    ),
    # --- Missing or ambiguous time ---
    (
        "kal shaam chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "24 ko 6 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "tomorrow 7 o'clock red velvet cake",
        {
            "product": "red velvet cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal 5 to 6 pm vanilla cake",
        {
            "product": "vanilla cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "tomorrow 6pm or 7pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "25 dec chocolate cake eggless",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": "eggless",
            "missing": ["time"],
        },
    ),
    # --- Missing, ambiguous, impossible, or past dates (never guess!) ---
    (
        "shaam 6 baje chocolate cake, eggless",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": "eggless",
            "missing": ["date"],
        },
    ),
    (
        "next week 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "this weekend 5pm red velvet",
        {
            "product": "red velvet cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "aaj ya kal 6pm vanilla cake",
        {
            "product": "vanilla cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "friday 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "10/12 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "2026-02-30 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "31 nov 5pm vanilla cake",
        {
            "product": "vanilla cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "yesterday 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "2026-12-10 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "5 ko 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "aaj subah 6 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    # --- Wrong / invalid / multi-missing messages ---
    (
        "tomorrow 25:00 chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "hello bhaiya order chahiye",
        {
            "product": None,
            "due": None,
            "customisation": None,
            "missing": ["product", "date", "time"],
        },
    ),
    (
        "eggless sugar free",
        {
            "product": None,
            "due": None,
            "customisation": "eggless sugar free",
            "missing": ["product", "date", "time"],
        },
    ),
    # --- Regression cases (Requirements 1-5) ---
    (
        "kal 6:30 pm chocolate cake 2 kg",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 30),
            "customisation": "2 kg",
            "missing": [],
        },
    ),
    (
        "kal shaam chocolate cake 2 kg",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": "2 kg",
            "missing": ["time"],
        },
    ),
    (
        "kal raat 12 baje cake",
        {
            "product": "cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal raat 1 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal raat 2 baje cake",
        {
            "product": "cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal raat 3 baje vanilla cake",
        {
            "product": "vanilla cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal raat 4 baje red velvet",
        {
            "product": "red velvet cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal 6pm chocolate cake and vanilla cake",
        {
            "product": None,
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": None,
            "missing": ["product"],
            "max_confidence": 0.49,
        },
    ),
    (
        "tomorrow 5pm 2 cakes",
        {
            "product": "cake",
            "due": ist(2026, 12, 19, 17, 0),
            "customisation": None,
            "missing": ["quantity"],
            "max_confidence": 0.49,
        },
    ),
    (
        "kal shaam 6 baje 2 chocolate cakes",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": None,
            "missing": ["quantity"],
            "max_confidence": 0.49,
        },
    ),
    (
        "kal shaam 6 baje bhaiya ek chocolate cake chahiye, eggless",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": "eggless",
            "missing": [],
        },
    ),
    (
        "Sunday 5pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 20, 17, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "next friday 6pm red velvet",
        {
            "product": "red velvet cake",
            "due": ist(2026, 12, 25, 18, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal raat saade 8 baje vanilla cake",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 19, 20, 30),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal raat sadhe 8 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 20, 30),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal dopahar dhai baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 14, 30),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal shaam pauney 7 baje red velvet",
        {
            "product": "red velvet cake",
            "due": ist(2026, 12, 19, 18, 45),
            "customisation": None,
            "missing": [],
        },
    ),
    # --- 30+ Adversarial cases ---
    (
        "kal 5pm vanilla cake 2-3 kg eggless",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 19, 17, 0),
            "customisation": "2-3 kg eggless",
            "missing": [],
        },
    ),
    (
        "tomorrow 4pm red velvet 2 pound",
        {
            "product": "red velvet cake",
            "due": ist(2026, 12, 19, 16, 0),
            "customisation": "2 pound",
            "missing": [],
        },
    ),
    (
        "tomorrow 4pm cake 12 pieces",
        {
            "product": "cake",
            "due": ist(2026, 12, 19, 16, 0),
            "customisation": "12 pieces",
            "missing": [],
        },
    ),
    (
        "tomorrow 4pm chocolate cake 2.5 kg",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 16, 0),
            "customisation": "2.5 kg",
            "missing": [],
        },
    ),
    (
        "kal 6:30 pm shaam chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 30),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal 6:30 am shaam chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal 18:30 am chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal 12:75 pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal 12 am chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "tomorrow midnight chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal raat 5 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal dhai baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal pauney 7 chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal saade 8 chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal shaam dhai kg chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": "dhai kg",
            "missing": ["time"],
        },
    ),
    (
        "tomorrow 5pm two vanilla cakes",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 19, 17, 0),
            "customisation": None,
            "missing": ["quantity"],
            "max_confidence": 0.49,
        },
    ),
    (
        "kal 6pm do chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": None,
            "missing": ["quantity"],
            "max_confidence": 0.49,
        },
    ),
    (
        "tomorrow 5pm 1 chocolate cake and 1 red velvet",
        {
            "product": None,
            "due": ist(2026, 12, 19, 17, 0),
            "customisation": None,
            "missing": ["product"],
            "max_confidence": 0.49,
        },
    ),
    (
        "kal 5pm chocolate and vanilla cake",
        {
            "product": None,
            "due": ist(2026, 12, 19, 17, 0),
            "customisation": None,
            "missing": ["product"],
            "max_confidence": 0.49,
        },
    ),
    (
        "next monday 11am vanilla cake",
        {
            "product": "vanilla cake",
            "due": ist(2026, 12, 21, 11, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "next sunday 6pm chocolate cake",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "ravivar shaam 6 baje chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 20, 18, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal 6:30 pm chocolate cake, happy 21st birthday",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 30),
            "customisation": "happy 21st birthday",
            "missing": [],
        },
    ),
    (
        "kal 6pm chocolate cake, 24 dec",
        {
            "product": "chocolate cake",
            "due": None,
            "customisation": None,
            "missing": ["date"],
        },
    ),
    (
        "tomorrow 5pm or morning 10am cake",
        {
            "product": "cake",
            "due": None,
            "customisation": None,
            "missing": ["time"],
        },
    ),
    (
        "kal 6pm bhaiya cake bhej dena please",
        {
            "product": "cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "aaj shaam 6 baje ek red velvet chahiye ji",
        {
            "product": "red velvet cake",
            "due": ist(2026, 12, 18, 18, 0),
            "customisation": None,
            "missing": [],
        },
    ),
    (
        "kal 5pm chocolate cake with 2 tier",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 17, 0),
            "customisation": "2 tier",
            "missing": [],
        },
    ),
    (
        "tomorrow 6pm 3x chocolate cake",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": None,
            "missing": ["quantity"],
            "max_confidence": 0.49,
        },
    ),
    (
        "kal 6pm chocolate cake, call 9876543210",
        {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": "call 9876543210",
            "missing": [],
        },
    ),
]


@pytest.mark.parametrize(("text", "expected"), PARSER_CASES, ids=[c[0] for c in PARSER_CASES])
def test_rule_based_parser_realistic_messages(text: str, expected: dict[str, Any]) -> None:
    parsed = parse_order_text(text, now=NOW).to_dict()
    assert parsed["product"] == expected["product"]
    assert parsed["due"] == expected["due"]
    assert parsed["customisation"] == expected["customisation"]
    assert parsed["missing"] == expected["missing"]
    assert 0.0 <= parsed["confidence"] <= 1.0
    if "max_confidence" in expected:
        assert parsed["confidence"] <= expected["max_confidence"]
    if not expected["missing"]:
        assert parsed["confidence"] >= 0.85


class TestParseOrderHandlerAndIAM:
    def test_requires_passcode_and_valid_text(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_PASSCODE", PASSCODE)

        unauth = parser_handler(
            {"headers": {"X-Demo-Passcode": "wrong"}, "body": json.dumps({"text": "tomorrow 6pm cake"})},
            now_fn=lambda: NOW,
        )
        assert unauth["statusCode"] == 401

        missing_text = parser_handler(
            {"headers": {"X-Demo-Passcode": PASSCODE}, "body": json.dumps({"text": "   "})},
            now_fn=lambda: NOW,
        )
        assert missing_text["statusCode"] == 400

        too_long = parser_handler(
            {"headers": {"X-Demo-Passcode": PASSCODE}, "body": json.dumps({"text": "a" * 501})},
            now_fn=lambda: NOW,
        )
        assert too_long["statusCode"] == 400

    def test_parse_order_200_uses_server_clock(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_PASSCODE", PASSCODE)

        res = parser_handler(
            {
                "headers": {"X-Demo-Passcode": PASSCODE},
                "body": json.dumps({"text": "kal shaam 6 baje chocolate cake, eggless"}),
            },
            now_fn=lambda: NOW,
        )
        assert res["statusCode"] == 200
        body = json.loads(res["body"])
        assert body == {
            "product": "chocolate cake",
            "due": ist(2026, 12, 19, 18, 0),
            "customisation": "eggless",
            "confidence": 1.0,
            "missing": [],
        }

    def test_template_parser_has_no_dynamodb_access_or_table_env(self) -> None:
        template_path = Path(__file__).resolve().parents[2] / "template.yaml"
        loader = type('TemplateLoader', (yaml.SafeLoader,), {})
        for intrinsic in ('!Equals','!Not','!If'):
            loader.add_constructor(intrinsic, lambda l, node: l.construct_sequence(node))
        for tag in ("!Ref", "!Sub", "!GetAtt"):
            loader.add_constructor(tag, lambda l, node: l.construct_scalar(node))

        data = yaml.load(template_path.read_text(encoding="utf-8"), Loader=loader)
        resources = data["Resources"]

        parser_fn = resources["ParserFunction"]["Properties"]
        assert parser_fn["Handler"] == "bakeslot.parser_handler.lambda_handler"
        role, logs = parser_fn["Policies"]
        assert logs == "AWSLambdaBasicExecutionRole"
        assert role == ["Accounts", {"Statement": [{"Effect": "Allow", "Action": "cognito-idp:AdminGetUser",
                         "Resource": "KitchenUsers.Arn"}]}, "AWS::NoValue"]
        assert "Environment" not in parser_fn
        assert "TABLE_NAME" not in data["Globals"]["Function"]["Environment"]["Variables"]

        event = parser_fn["Events"]["PostParseOrder"]["Properties"]
        assert event["Path"] == "/parse-order"
        assert event["Method"] == "POST"
