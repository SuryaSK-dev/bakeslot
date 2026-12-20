"""Moto-backed tests for GET /schedule, POST /disruptions, and POST /disruptions/{id}/approve."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import boto3
import pytest
import yaml
from botocore.exceptions import ClientError
from moto import mock_aws

from bakeslot.models import IST
from bakeslot.orders_handler import lambda_handler as orders_handler
from bakeslot.recovery_handler import lambda_handler as recovery_handler
from bakeslot.schedule_handler import lambda_handler as schedule_handler

TABLE_NAME = "bakeslot-test-table"
PASSCODE = "secret-123"


def ist(hour: int, minute: int, day: int = 24) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


def _create_table(client: Any) -> None:
    client.create_table(
        TableName=TABLE_NAME,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
            {"AttributeName": "GSI1PK", "AttributeType": "S"},
            {"AttributeName": "GSI1SK", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "GSI1",
                "KeySchema": [
                    {"AttributeName": "GSI1PK", "KeyType": "HASH"},
                    {"AttributeName": "GSI1SK", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    )


@pytest.fixture()
def ddb_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
    monkeypatch.setenv("DEMO_PASSCODE", PASSCODE)
    with mock_aws():
        client = boto3.client("dynamodb", region_name="ap-south-1")
        _create_table(client)
        yield client


def _headers(passcode: str | None = PASSCODE, idem_key: str | None = None) -> dict[str, str]:
    hdrs: dict[str, str] = {}
    if passcode is not None:
        hdrs["X-Demo-Passcode"] = passcode
    if idem_key is not None:
        hdrs["Idempotency-Key"] = idem_key
    return hdrs


def _book_order(
    ddb_client: Any,
    *,
    due: datetime,
    now: datetime,
    idem_key: str,
    product: str = "chocolate cake",
) -> dict[str, Any]:
    res = orders_handler(
        {
            "headers": _headers(idem_key=idem_key),
            "body": json.dumps({"product": product, "due": due.isoformat()}),
        },
        client=ddb_client,
        now_fn=lambda: now,
    )
    assert res["statusCode"] == 201
    return json.loads(res["body"])


class TestScheduleEndpoint:
    def test_requires_passcode_and_valid_date(self, ddb_client: Any) -> None:
        unauth = schedule_handler(
            {"headers": _headers(passcode="wrong"), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )
        assert unauth["statusCode"] == 401

        missing_date = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {}},
            client=ddb_client,
        )
        assert missing_date["statusCode"] == 400

        bad_date = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "24-12-2026"}},
            client=ddb_client,
        )
        assert bad_date["statusCode"] == 400

    def test_returns_orders_and_steps_for_date_only(self, ddb_client: Any) -> None:
        ord_a = _book_order(ddb_client, due=ist(18, 0, day=24), now=ist(10, 0, day=24), idem_key="k-a")
        ord_b = _book_order(ddb_client, due=ist(13, 0, day=24), now=ist(8, 0, day=24), idem_key="k-b")
        _book_order(ddb_client, due=ist(15, 0, day=25), now=ist(10, 0, day=24), idem_key="k-other-day")

        res = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )
        assert res["statusCode"] == 200
        body = json.loads(res["body"])
        assert body["date"] == "2026-12-24"
        assert [o["order_id"] for o in body["orders"]] == [ord_b["order_id"], ord_a["order_id"]]
        for order in body["orders"]:
            assert [s["step"] for s in order["steps"]] == ["prep", "bake", "decorate", "ride"]
        assert len(body["slots"]) == 20


class TestDisruptionsAndApproval:
    def test_all_disruption_routes_require_passcode(self, ddb_client: Any) -> None:
        r1 = recovery_handler(
            {
                "routeKey": "POST /disruptions",
                "headers": _headers(passcode=None),
                "body": json.dumps(
                    {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(16, 0).isoformat()}
                ),
            },
            client=ddb_client,
            now_fn=lambda: ist(11, 0),
        )
        assert r1["statusCode"] == 401

        r2 = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": "missing"},
                "headers": _headers(passcode="bad"),
            },
            client=ddb_client,
            now_fn=lambda: ist(11, 0),
        )
        assert r2["statusCode"] == 401

    def test_post_disruptions_saves_proposed_plan_without_changing_bookings(self, ddb_client: Any) -> None:
        # ORD-AM: due 11:30 (bakes 08:30-09:15, unaffected)
        # ORD-1: due 17:00 (bakes 14:00-14:45, affected by 14:00-16:00)
        # ORD-2: due 17:45 (bakes 14:45-15:30, affected by 14:00-16:00)
        ord_am = _book_order(ddb_client, due=ist(11, 30), now=ist(6, 0), idem_key="am")
        ord_1 = _book_order(ddb_client, due=ist(17, 0), now=ist(6, 0), idem_key="o1")
        ord_2 = _book_order(ddb_client, due=ist(17, 45), now=ist(6, 0), idem_key="o2")

        before_sched = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )

        # At now=13:45: ORD-1 prep (13:30-14:00) is in progress -> kept fixed -> ORD-1 moves to 19:00;
        # ORD-2 prep (14:15-14:45) has not started -> can bake earlier or later.
        res = recovery_handler(
            {
                "routeKey": "POST /disruptions",
                "headers": _headers(),
                "body": json.dumps(
                    {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(16, 0).isoformat()}
                ),
            },
            client=ddb_client,
            now_fn=lambda: ist(13, 45),
        )
        assert res["statusCode"] == 201
        plan = json.loads(res["body"])
        assert plan["status"] == "Proposed"
        assert plan["unaffected_order_ids"] == [ord_am["order_id"]]
        assert [c["order_id"] for c in plan["changes"]] == [ord_1["order_id"], ord_2["order_id"]]

        # Verify zero bookings or slots changed before approval.
        after_sched = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )
        assert after_sched["body"] == before_sched["body"]

    def test_approve_applies_plan_atomically_updates_slots_and_blocks_outage(self, ddb_client: Any) -> None:
        # ORD-1 due 17:00 -> prep 13:30-14:00, bake 14:00-14:45, decorate 15:45-16:30, ride 16:30-17:00
        # ORD-2 due 18:00 -> prep 14:30-15:00, bake 15:00-15:45, decorate 16:45-17:30, ride 17:30-18:00
        ord_1 = _book_order(ddb_client, due=ist(17, 0), now=ist(6, 0), idem_key="o1")
        ord_2 = _book_order(ddb_client, due=ist(18, 0), now=ist(6, 0), idem_key="o2")

        disruption = recovery_handler(
            {
                "routeKey": "POST /disruptions",
                "headers": _headers(),
                "body": json.dumps(
                    {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(16, 0).isoformat()}
                ),
            },
            client=ddb_client,
            now_fn=lambda: ist(13, 45),
        )
        plan = json.loads(disruption["body"])
        plan_id = plan["plan_id"]

        approve = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan_id},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(13, 46),
        )
        assert approve["statusCode"] == 200
        approved_body = json.loads(approve["body"])
        assert approved_body["status"] == "Approved"

        # Check updated schedule & slots
        sched = json.loads(
            schedule_handler(
                {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
                client=ddb_client,
            )["body"]
        )
        orders_by_id = {o["order_id"]: o for o in sched["orders"]}
        assert orders_by_id[ord_1["order_id"]]["version"] == 2
        assert orders_by_id[ord_2["order_id"]]["version"] == 2
        assert orders_by_id[ord_1["order_id"]]["due"] == ist(19, 0).isoformat()

        # All 8 OVEN slots in 14:00-16:00 are now marked as outage slots, and no order bakes in 14:00-16:00.
        outage_slots = [s for s in sched["slots"] if s["kind"] == "outage"]
        assert len(outage_slots) == 8
        assert all(s["resource"] == "OVEN" for s in outage_slots)
        for o in sched["orders"]:
            bake = o["schedule"]["bake"]
            assert not (
                datetime.fromisoformat(bake["start"]) < ist(16, 0)
                and datetime.fromisoformat(bake["end"]) > ist(14, 0)
            )

        # Old released slots (e.g. ORD-1's original 16:30-17:00 ride) were deleted if unused.
        assert "Item" not in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "DAY#2026-12-24"}, "SK": {"S": "RIDER#1630"}}
        )

        # Re-approving the already approved plan returns 409 and changes nothing.
        second_approve = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan_id},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(13, 47),
        )
        assert second_approve["statusCode"] == 409

    def test_stale_plan_when_new_order_claims_target_slot_returns_409_and_changes_nothing(
        self, ddb_client: Any
    ) -> None:
        # ORD-1 due 17:00 -> bakes 14:00-14:45. Outage 14:00-16:00 proposes moving ORD-1 to due 19:00.
        ord_1 = _book_order(ddb_client, due=ist(17, 0), now=ist(6, 0), idem_key="o1")
        plan = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(16, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(13, 45),
            )["body"]
        )

        # Before approval, another order grabs due=19:00!
        ord_sneak = _book_order(ddb_client, due=ist(19, 0), now=ist(13, 45), idem_key="sneak")
        before_sched = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )["body"]

        approve = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(13, 46),
        )
        assert approve["statusCode"] == 409

        # Nothing changed: ORD-1 still version 1 at 17:00, ord_sneak intact, plan still Proposed.
        after_sched = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )["body"]
        assert after_sched == before_sched
        orders_by_id = {o["order_id"]: o for o in json.loads(after_sched)["orders"]}
        assert orders_by_id[ord_1["order_id"]]["version"] == 1
        assert orders_by_id[ord_sneak["order_id"]]["version"] == 1

        stored_plan = ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": f"PLAN#{plan['plan_id']}"}, "SK": {"S": "META"}}
        )["Item"]
        assert stored_plan["status"]["S"] == "Proposed"

    def test_stale_plan_when_order_version_changed_returns_409(self, ddb_client: Any) -> None:
        _book_order(ddb_client, due=ist(17, 0), now=ist(6, 0), idem_key="o1")

        plan_a = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(15, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(13, 45),
            )["body"]
        )
        plan_b = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(16, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(13, 45),
            )["body"]
        )

        ok = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan_a["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(13, 46),
        )
        assert ok["statusCode"] == 200

        stale = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan_b["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(13, 47),
        )
        assert stale["statusCode"] == 409

    def test_approve_unfulfillable_order_updates_status_and_releases_future_slots(self, ddb_client: Any) -> None:
        ord_u = _book_order(ddb_client, due=ist(18, 0), now=ist(10, 0), idem_key="u1")
        plan = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(15, 0).isoformat(), "end": ist(21, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(14, 55),
            )["body"]
        )
        assert plan["changes"][0]["outcome"] == "UNFULFILLABLE"

        approve = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(14, 56),
        )
        assert approve["statusCode"] == 200

        order_item = ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": f"ORDER#{ord_u['order_id']}"}, "SK": {"S": "META"}}
        )["Item"]
        assert order_item["status"]["S"] == "Unfulfillable"
        assert order_item["version"]["N"] == "2"
        # Finished prep (14:30-15:00) stayed; future ride (17:30-18:00) was released.
        assert "Item" in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "DAY#2026-12-24"}, "SK": {"S": "BAKER#1430"}}
        )
        assert "Item" not in ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": "DAY#2026-12-24"}, "SK": {"S": "RIDER#1730"}}
        )

    def test_approve_missing_plan_returns_404_and_exhausted_conflicts_return_503(
        self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        missing = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": "nope"},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(12, 0),
        )
        assert missing["statusCode"] == 404

        plan = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(15, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(12, 0),
            )["body"]
        )
        monkeypatch.setattr("bakeslot.recovery.time.sleep", lambda _s: None)
        conflict_err = ClientError(
            {"Error": {"Code": "TransactionConflictException", "Message": "Busy"}},
            "TransactWriteItems",
        )
        with patch.object(ddb_client, "transact_write_items", side_effect=conflict_err):
            res_503 = recovery_handler(
                {
                    "routeKey": "POST /disruptions/{id}/approve",
                    "pathParameters": {"id": plan["plan_id"]},
                    "headers": _headers(),
                },
                client=ddb_client,
                now_fn=lambda: ist(12, 1),
            )
        assert res_503["statusCode"] == 503
        assert "try again" in json.loads(res_503["body"])["message"].lower()

    def test_approve_rejects_over_100_transaction_items(self, ddb_client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        plan = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(15, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(12, 0),
            )["body"]
        )
        monkeypatch.setattr("bakeslot.recovery.MAX_TRANSACT_ITEMS", 3)
        res = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(12, 1),
        )
        assert res["statusCode"] == 400
        assert json.loads(res["body"])["error"] == "TRANSACTION_TOO_LARGE"

    def test_approve_returns_stale_when_moved_step_new_start_earlier_than_now(
        self, ddb_client: Any
    ) -> None:
        # ORD-1 due 17:00 -> prep 13:30-14:00, bake 14:00-14:45, decorate 15:45-16:30, ride 16:30-17:00.
        ord_1 = _book_order(ddb_client, due=ist(17, 0), now=ist(6, 0), idem_key="o-new-past")
        # Outage 14:00-16:00 proposed at 11:00 -> KEPT_PROMISE moves prep to 12:45-13:15 and bake to 13:15-14:00.
        plan = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(16, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(11, 0),
            )["body"]
        )
        assert plan["changes"][0]["outcome"] == "KEPT_PROMISE"

        before_sched = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )["body"]

        # Approve at 12:50 -> moved new prep.start (12:45) is earlier than now (12:50) -> STALE (409).
        approve = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(12, 50),
        )
        assert approve["statusCode"] == 409

        after_sched = schedule_handler(
            {"headers": _headers(), "queryStringParameters": {"date": "2026-12-24"}},
            client=ddb_client,
        )["body"]
        assert after_sched == before_sched
        order_item = ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": f"ORDER#{ord_1['order_id']}"}, "SK": {"S": "META"}}
        )["Item"]
        assert order_item["version"]["N"] == "1"

    def test_approve_returns_stale_when_moved_step_old_start_passed_after_created_at(
        self, ddb_client: Any
    ) -> None:
        # ORD-1 due 17:00 -> prep 13:30-14:00, bake 14:00-14:45.
        ord_1 = _book_order(ddb_client, due=ist(17, 0), now=ist(6, 0), idem_key="o-old-passed")
        # Proposed at 13:45 (prep in progress -> fixed; bake 14:00-14:45 moves to 16:00-16:45).
        plan = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(14, 0).isoformat(), "end": ist(16, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(13, 45),
            )["body"]
        )

        # Approved at 14:05 -> old bake.start (14:00) passed after created_at (13:45) -> STALE (409).
        approve = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(14, 5),
        )
        assert approve["statusCode"] == 409

        order_item = ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": f"ORDER#{ord_1['order_id']}"}, "SK": {"S": "META"}}
        )["Item"]
        assert order_item["version"]["N"] == "1"
        stored_plan = ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": f"PLAN#{plan['plan_id']}"}, "SK": {"S": "META"}}
        )["Item"]
        assert stored_plan["status"]["S"] == "Proposed"

    def test_approve_allows_unchanged_steps_and_bake_in_progress_redo(self, ddb_client: Any) -> None:
        # Part A: unchanged non-fixed step whose start is < now must NOT trigger STALE.
        # ORD-R due 17:00 -> prep 13:30-14:00, bake 14:00-14:45, decorate 15:45-16:30, ride 16:30-17:00.
        # ORD-BLK due 17:45 -> decorate 16:30-17:15, ride 17:15-17:45 (forces ORD-R decorate to stay at 15:45-16:30).
        ord_r = _book_order(ddb_client, due=ist(17, 0), now=ist(6, 0), idem_key="o-unchanged")
        _book_order(ddb_client, due=ist(17, 45), now=ist(6, 0), idem_key="o-blk")
        # Rider outage 16:30-17:00 proposed at 15:40: decorate (15:45-16:30) is non-fixed & UNCHANGED;
        # only ride moves (16:30-17:00 -> 17:30-18:00).
        plan_r = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "RIDER", "start": ist(16, 30).isoformat(), "end": ist(17, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(15, 40),
            )["body"]
        )
        assert plan_r["changes"][0]["old_schedule"]["decorate"] == plan_r["changes"][0]["new_schedule"]["decorate"]
        assert plan_r["changes"][0]["order_id"] == ord_r["order_id"]
        # Approved at 15:50 -> unchanged decorate (15:45) is < now (15:50) and passed after created_at (15:40),
        # but because decorate did not move, approval succeeds.
        ok_r = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan_r["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(15, 50),
        )
        assert ok_r["statusCode"] == 200

        # Part B: bake in progress hit by oven outage (redoes prep 13:30 and bake 14:00 which were < created_at 14:15).
        _book_order(ddb_client, due=ist(17, 0, day=25), now=ist(6, 0, day=25), idem_key="o-bake-redo")
        plan_b = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {
                            "resource": "OVEN",
                            "start": ist(14, 0, day=25).isoformat(),
                            "end": ist(16, 0, day=25).isoformat(),
                        }
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(14, 15, day=25),
            )["body"]
        )
        ok_b = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan_b["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(14, 20, day=25),
        )
        assert ok_b["statusCode"] == 200

    def test_approve_returns_stale_for_unfulfillable_when_old_start_passed_after_created_at(
        self, ddb_client: Any
    ) -> None:
        # ORD-U due 18:00 -> prep 14:30-15:00, bake 15:00-15:45.
        ord_u = _book_order(ddb_client, due=ist(18, 0), now=ist(10, 0), idem_key="o-unfulf-stale")
        # Proposed at 14:50 (prep in progress -> fixed; bake 15:00-15:45 is unstarted & UNFULFILLABLE).
        plan = json.loads(
            recovery_handler(
                {
                    "routeKey": "POST /disruptions",
                    "headers": _headers(),
                    "body": json.dumps(
                        {"resource": "OVEN", "start": ist(15, 0).isoformat(), "end": ist(21, 0).isoformat()}
                    ),
                },
                client=ddb_client,
                now_fn=lambda: ist(14, 50),
            )["body"]
        )
        assert plan["changes"][0]["outcome"] == "UNFULFILLABLE"

        # Approved at 15:05 -> old bake.start (15:00) passed after created_at (14:50) -> STALE (409).
        approve = recovery_handler(
            {
                "routeKey": "POST /disruptions/{id}/approve",
                "pathParameters": {"id": plan["plan_id"]},
                "headers": _headers(),
            },
            client=ddb_client,
            now_fn=lambda: ist(15, 5),
        )
        assert approve["statusCode"] == 409
        order_item = ddb_client.get_item(
            TableName=TABLE_NAME, Key={"PK": {"S": f"ORDER#{ord_u['order_id']}"}, "SK": {"S": "META"}}
        )["Item"]
        assert order_item["status"]["S"] == "Confirmed"
        assert order_item["version"]["N"] == "1"

    def test_create_disruption_plan_flags_can_apply_false_over_100_items(self, ddb_client: Any) -> None:
        # 5 orders on Dec 24 + full-day oven outage (06:00-21:00 = 60 slots) -> >100 transaction items.
        for idx, due_hour in enumerate((10, 12, 14, 16, 18)):
            _book_order(ddb_client, due=ist(due_hour, 0), now=ist(6, 0), idem_key=f"bulk-{idx}")

        res = recovery_handler(
            {
                "routeKey": "POST /disruptions",
                "headers": _headers(),
                "body": json.dumps(
                    {"resource": "OVEN", "start": ist(6, 0).isoformat(), "end": ist(21, 0).isoformat()}
                ),
            },
            client=ddb_client,
            now_fn=lambda: ist(6, 0),
        )
        assert res["statusCode"] == 201
        plan = json.loads(res["body"])
        assert plan["can_apply"] is False
        assert "100" in plan["can_apply_reason"]

        # Normal small disruption has can_apply=True.
        small_res = recovery_handler(
            {
                "routeKey": "POST /disruptions",
                "headers": _headers(),
                "body": json.dumps(
                    {"resource": "OVEN", "start": ist(14, 0, day=25).isoformat(), "end": ist(15, 0, day=25).isoformat()}
                ),
            },
            client=ddb_client,
            now_fn=lambda: ist(10, 0, day=25),
        )
        assert small_res["statusCode"] == 201
        small_plan = json.loads(small_res["body"])
        assert small_plan["can_apply"] is True


def test_template_has_cors_get_routes_and_least_privilege_iam() -> None:
    template_path = Path(__file__).resolve().parents[2] / "template.yaml"
    # Parse YAML ignoring SAM intrinsic tags like !Ref / !Sub / !GetAtt.
    loader = type('TemplateLoader', (yaml.SafeLoader,), {})
    for intrinsic in ('!Equals','!Not','!If'):
        loader.add_constructor(intrinsic, lambda l, node: l.construct_sequence(node))
    for tag in ("!Ref", "!Sub", "!GetAtt"):
        loader.add_constructor(tag, lambda l, node: l.construct_scalar(node))

    data = yaml.load(template_path.read_text(encoding="utf-8"), Loader=loader)
    resources = data["Resources"]

    cors = resources["BakeSlotHttpApi"]["Properties"]["CorsConfiguration"]
    assert "GET" in cors["AllowMethods"]
    assert "POST" in cors["AllowMethods"]

    schedule_actions = resources["ScheduleFunction"]["Properties"]["Policies"][1]["Statement"][0]["Action"]
    assert schedule_actions == ["dynamodb:Query"]

    orders_actions = resources["OrdersFunction"]["Properties"]["Policies"][1]["Statement"][0]["Action"]
    assert set(orders_actions) == {
        "dynamodb:GetItem",
        "dynamodb:Query",
        "dynamodb:PutItem",
        "dynamodb:ConditionCheckItem",
    }

    recovery_actions = resources["RecoveryFunction"]["Properties"]["Policies"][1]["Statement"][0]["Action"]
    assert set(recovery_actions) == {
        "dynamodb:GetItem",
        "dynamodb:Query",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
        "dynamodb:ConditionCheckItem",
    }
