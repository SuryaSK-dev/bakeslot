"""Free, rule-based English and Hinglish order text parser for BakeSlot."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from bakeslot.models import IST, to_ist

# Ordered from most specific to generic so multi-word phrases win over single flavour words.
TIER1_PRODUCT_PATTERNS: tuple[tuple[re.Pattern[str], str, float], ...] = (
    (re.compile(r"\bred\s*velvet\s+cakes?\b", re.IGNORECASE), "red velvet cake", 0.35),
    (re.compile(r"\bchocolate\s+cakes?\b", re.IGNORECASE), "chocolate cake", 0.35),
    (re.compile(r"\bchoc(?:o)?\s+cakes?\b", re.IGNORECASE), "chocolate cake", 0.35),
    (re.compile(r"\bvanilla\s+cakes?\b", re.IGNORECASE), "vanilla cake", 0.35),
    (re.compile(r"\b(?:classic|plain)\s+cakes?\b", re.IGNORECASE), "cake", 0.30),
    (re.compile(r"\bred\s*velvet\b", re.IGNORECASE), "red velvet cake", 0.35),
)

TIER2_FLAVOUR_PATTERNS: tuple[tuple[re.Pattern[str], str, float], ...] = (
    (
        re.compile(
            r"\b(?:chocolate|choco)\b(?!\s+(?:chips?|icing|frosting|cream|drizzle|glaze|sauce|filling|sprinkles?)\b)",
            re.IGNORECASE,
        ),
        "chocolate cake",
        0.30,
    ),
    (
        re.compile(
            r"\bvanilla\b(?!\s+(?:chips?|icing|frosting|cream|drizzle|glaze|sauce|filling|essence)\b)",
            re.IGNORECASE,
        ),
        "vanilla cake",
        0.30,
    ),
)

TIER3_GENERIC_CAKE_PATTERN = (re.compile(r"\bcakes?\b", re.IGNORECASE), "cake", 0.25)

WORD_QUANTITIES: dict[str, int] = {
    "ek": 1,
    "one": 1,
    "two": 2,
    "do": 2,
    "three": 3,
    "teen": 3,
    "four": 4,
    "char": 4,
    "five": 5,
    "paanch": 5,
    "panch": 5,
    "six": 6,
    "dozen": 12,
}

# Weight/size/pack expressions must never be interpreted as times, dates, or cake quantities.
UNIT_PHRASE_RE = re.compile(
    r"\b(?:\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?|"
    r"(?:dhai|dhaai|dhaaee|dedh|ded|sava|sawa|sadhe|saadhe|saade|sade|paune|pauney|pone))\s*"
    r"(?:kgs?|kilos?|gms?|grams?|g|pounds?|lbs?|pieces?|pcs?|pc|tiers?|%)\b",
    re.IGNORECASE,
)

MILESTONE_ORDINAL_RE = re.compile(
    r"\b\d{1,2}(?:st|nd|rd|th)\s+(?:birthday|bday|anniversary)\b|"
    r"\b(?:birthday|bday|anniversary)\s+\d{1,2}(?:st|nd|rd|th)\b",
    re.IGNORECASE,
)

PHONE_RE = re.compile(r"\b\d{7,}\b")

MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

WEEKDAY_MAP: dict[str, int] = {
    "monday": 0,
    "mon": 0,
    "somwar": 0,
    "somvar": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "mangalwar": 1,
    "mangalvar": 1,
    "wednesday": 2,
    "wed": 2,
    "budhwar": 2,
    "budhvar": 2,
    "thursday": 3,
    "thu": 3,
    "thurs": 3,
    "guruwar": 3,
    "guruvar": 3,
    "brihaspatiwar": 3,
    "friday": 4,
    "fri": 4,
    "shukrawar": 4,
    "shukravar": 4,
    "saturday": 5,
    "sat": 5,
    "shaniwar": 5,
    "shanivar": 5,
    "sunday": 6,
    "sun": 6,
    "raviwar": 6,
    "ravivar": 6,
    "itwar": 6,
    "itvaar": 6,
}

PREFIX_CUES = (
    r"(?:subah|subha|savere|morning|mrng|dopahar|dopeher|afternoon|aft|"
    r"shaam|sham|evening|eve|evng|raat|rat|night)"
)
SUFFIX_CUES = (
    r"(?:a\.?m\.?|p\.?m\.?|subah|subha|savere|morning|mrng|dopahar|dopeher|afternoon|aft|"
    r"shaam|sham|evening|eve|evng|raat|rat|night)"
)

MONTH_NAMES_RE = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))
WEEKDAY_NAMES_RE = "|".join(sorted(WEEKDAY_MAP.keys(), key=len, reverse=True))

VAGUE_DATE_RE = re.compile(
    r"\b(?:next\s+week|this\s+week|is\s+hafte|agle\s+hafte|weekend|this\s+weekend|"
    r"sometime|kabhi|soon|jaldi|later|baad\s+mein|yesterday|beeta\s+kal)\b",
    re.IGNORECASE,
)

TIME_WINDOW_RE = re.compile(
    r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)?\s*(?:to|-|or|ya)\s*"
    r"\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|baje)\b|"
    r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|baje)\s*(?:to|-|or|ya)\s*"
    r"\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|baje)?\b",
    re.IGNORECASE,
)

VAGUE_TIME_WORD_RE = re.compile(rf"\b{SUFFIX_CUES}\b", re.IGNORECASE)

GLOBAL_NOISE_WORDS = frozenset(
    {
        "bhai",
        "bhaiya",
        "bhaiyya",
        "bhej",
        "bhejdena",
        "bhejo",
        "chahie",
        "chahiye",
        "chaiye",
        "didi",
        "hello",
        "hey",
        "hi",
        "ji",
        "kindly",
        "madam",
        "mam",
        "order",
        "please",
        "pls",
        "plz",
        "sir",
        "thank",
        "thanks",
        "ty",
    }
)

FILLER_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "at",
        "baje",
        "book",
        "deliver",
        "delivery",
        "dena",
        "do",
        "ek",
        "for",
        "in",
        "ka",
        "kar",
        "kardo",
        "karna",
        "karo",
        "ke",
        "ki",
        "ko",
        "lena",
        "liye",
        "make",
        "me",
        "need",
        "on",
        "one",
        "or",
        "pe",
        "send",
        "the",
        "to",
        "want",
        "with",
        "ya",
    }
)


@dataclass(frozen=True)
class ParsedOrder:
    """Structured parse output returned by `parse_order_text`."""

    product: str | None
    due: str | None
    customisation: str | None
    confidence: float
    missing: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "due": self.due,
            "customisation": self.customisation,
            "confidence": self.confidence,
            "missing": self.missing,
        }


def _strip_spans(text: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return text
    merged: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if not merged or s > merged[-1][1]:
            merged.append((s, e))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))

    parts: list[str] = []
    cursor = 0
    for s, e in merged:
        parts.append(text[cursor:s])
        parts.append(" " * (e - s))
        cursor = e
    parts.append(text[cursor:])
    return "".join(parts)


def _clean_customisation(remaining: str) -> str | None:
    chunks = [c.strip(" .:-;!?") for c in remaining.split(",")]
    cleaned_chunks: list[str] = []
    for chunk in chunks:
        if not chunk:
            continue
        tokens = [
            tok for tok in chunk.split() if tok.lower().strip(".:;!?") not in GLOBAL_NOISE_WORDS
        ]
        while tokens and tokens[0].lower().strip(".:;!?") in FILLER_WORDS:
            tokens.pop(0)
        while tokens and tokens[-1].lower().strip(".:;!?") in FILLER_WORDS:
            tokens.pop()
        if tokens:
            cleaned_chunks.append(" ".join(tokens))
    joined = ", ".join(cleaned_chunks).strip(" ,.:;-!?")
    return joined or None


def _overlaps_any(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    return any(span[0] < e and span[1] > s for s, e in spans)


def _find_products(
    text: str,
) -> tuple[str | None, list[tuple[int, int]], float, bool, bool, list[tuple[tuple[int, int], str, float, bool]]]:
    """Locate product mentions in `text` without yet consuming numeric quantities."""
    masked_units = _strip_spans(text, [m.span() for m in UNIT_PHRASE_RE.finditer(text)])

    matched: list[tuple[tuple[int, int], str, float, bool]] = []
    taken_spans: list[tuple[int, int]] = []

    for pattern, canonical, score in TIER1_PRODUCT_PATTERNS:
        for m in pattern.finditer(masked_units):
            if not _overlaps_any(m.span(), taken_spans):
                is_plural = m.group(0).lower().rstrip().endswith("cakes")
                matched.append((m.span(), canonical, score, is_plural))
                taken_spans.append(m.span())

    for pattern, canonical, score in TIER2_FLAVOUR_PATTERNS:
        for m in pattern.finditer(masked_units):
            if not _overlaps_any(m.span(), taken_spans):
                matched.append((m.span(), canonical, score, False))
                taken_spans.append(m.span())

    gen_pat, gen_canonical, gen_score = TIER3_GENERIC_CAKE_PATTERN
    for m in gen_pat.finditer(masked_units):
        if not _overlaps_any(m.span(), taken_spans):
            is_plural = m.group(0).lower().endswith("cakes")
            matched.append((m.span(), gen_canonical, gen_score, is_plural))
            taken_spans.append(m.span())

    if not matched:
        return None, [], 0.0, False, False, []

    matched.sort(key=lambda item: item[0][0])
    product_spans = [item[0] for item in matched]
    plural_invalid = any(item[3] for item in matched)

    if len(matched) > 1:
        return None, product_spans, 0.15, True, plural_invalid, matched

    _, product, score, _ = matched[0]
    return product, product_spans, score, False, plural_invalid, matched


def _extract_quantity(
    text: str,
    matched: list[tuple[tuple[int, int], str, float, bool]],
    excluded_spans: list[tuple[int, int]],
) -> tuple[bool, list[tuple[int, int]]]:
    """Check quantity tokens immediately preceding matched products after date/time/units are masked."""
    if not matched:
        return False, []

    masked = _strip_spans(text, excluded_spans)
    word_qty_alternation = "|".join(WORD_QUANTITIES.keys())
    qty_before_re = re.compile(
        rf"(?:^|\s)(?:qty\s*)?(?:(\d+)\s*x?|({word_qty_alternation}))\s*$",
        re.IGNORECASE,
    )

    quantity_invalid = any(item[3] for item in matched)
    qty_spans: list[tuple[int, int]] = []
    for prod_span, _, _, _ in matched:
        prefix = masked[: prod_span[0]]
        qty_match = qty_before_re.search(prefix)
        if qty_match:
            num_str = qty_match.group(1)
            word_str = qty_match.group(2)
            qty_val = int(num_str) if num_str is not None else WORD_QUANTITIES[word_str.lower()]
            raw_slice = qty_match.group(0)
            lead_ws = len(raw_slice) - len(raw_slice.lstrip())
            qty_spans.append((qty_match.start() + lead_ws, prod_span[0]))
            if qty_val != 1:
                quantity_invalid = True

    return quantity_invalid, qty_spans


def _resolve_year_for_month_day(today: date, month: int, day: int) -> date | None:
    year = today.year
    if (month, day) < (today.month, today.day):
        year += 1
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _extract_date(text: str, today: date) -> tuple[date | None, list[tuple[int, int]], bool]:
    """Return (resolved_date, consumed_spans, ambiguous_or_invalid)."""
    candidates: list[tuple[date | None, tuple[int, int], bool]] = []

    def add_candidate(d: date | None, span: tuple[int, int], bad: bool = False) -> None:
        for _, existing_span, _ in candidates:
            if span[0] < existing_span[1] and span[1] > existing_span[0]:
                return
        candidates.append((d, span, bad))

    # 1. ISO date YYYY-MM-DD
    for m in re.finditer(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            add_candidate(d, m.span(), d < today)
        except ValueError:
            add_candidate(None, m.span(), True)

    # 2. Numeric slash/dash DD/MM[/YYYY]
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", text):
        first, second = int(m.group(1)), int(m.group(2))
        yr_raw = m.group(3)
        if first <= 12 and second <= 12 and first != second:
            add_candidate(None, m.span(), True)
            continue
        day_num, month_num = first, second
        try:
            if yr_raw:
                yr = int(yr_raw) if len(yr_raw) == 4 else 2000 + int(yr_raw)
                d = date(yr, month_num, day_num)
            else:
                d = _resolve_year_for_month_day(today, month_num, day_num)
            add_candidate(d, m.span(), d is None or d < today)
        except ValueError:
            add_candidate(None, m.span(), True)

    # 3. Day + Month name (e.g. "24 dec", "24th december 2026")
    for m in re.finditer(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTH_NAMES_RE})(?:\s*,?\s*(\d{{4}}))?\b",
        text,
        re.IGNORECASE,
    ):
        day_num = int(m.group(1))
        month_num = MONTH_MAP[m.group(2).lower()]
        yr_raw = m.group(3)
        try:
            if yr_raw:
                d = date(int(yr_raw), month_num, day_num)
            else:
                d = _resolve_year_for_month_day(today, month_num, day_num)
            add_candidate(d, m.span(), d is None or d < today)
        except ValueError:
            add_candidate(None, m.span(), True)

    # 4. Month name + Day (e.g. "dec 24", "december 24, 2026")
    for m in re.finditer(
        rf"\b({MONTH_NAMES_RE})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s*(\d{{4}}))?\b",
        text,
        re.IGNORECASE,
    ):
        month_num = MONTH_MAP[m.group(1).lower()]
        day_num = int(m.group(2))
        yr_raw = m.group(3)
        try:
            if yr_raw:
                d = date(int(yr_raw), month_num, day_num)
            else:
                d = _resolve_year_for_month_day(today, month_num, day_num)
            add_candidate(d, m.span(), d is None or d < today)
        except ValueError:
            add_candidate(None, m.span(), True)

    # 5. Relative English & Hinglish day words
    rel_patterns: tuple[tuple[str, int], ...] = (
        (r"\bday\s+after\s+tomorrow\b", 2),
        (r"\b(?:parso|parson)\b", 2),
        (r"\b(?:narso|narson)\b", 3),
        (r"\b(?:tomorrow|tmrw|tommorow|kal)\b", 1),
        (r"\b(?:today|aaj)\b", 0),
    )
    for pat, offset in rel_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            add_candidate(today + timedelta(days=offset), m.span(), False)

    # 6. Weekday names (e.g. "Sunday", "next friday", "ravivar")
    for m in re.finditer(
        rf"\b(?:(next|agle|agla|this|coming|is|on)\s+)?({WEEKDAY_NAMES_RE})\b",
        text,
        re.IGNORECASE,
    ):
        mod = (m.group(1) or "").lower()
        target_wd = WEEKDAY_MAP[m.group(2).lower()]
        today_wd = today.weekday()
        if mod in {"next", "agle", "agla"}:
            if target_wd <= today_wd:
                days_ahead = (target_wd - today_wd) % 7 or 7
                add_candidate(today + timedelta(days=days_ahead), m.span(), False)
            else:
                # e.g. on Friday, "next Sunday" is ambiguous between +2 and +9 days.
                add_candidate(None, m.span(), True)
        else:
            if target_wd == today_wd:
                # Bare same-day weekday (e.g. "friday" on Friday) is ambiguous (today vs +7).
                add_candidate(None, m.span(), True)
            else:
                days_ahead = (target_wd - today_wd) % 7
                add_candidate(today + timedelta(days=days_ahead), m.span(), False)

    # 7. Explicit Indian day marker without month: "24 ko", "24 tarikh", "24th"
    for m in re.finditer(
        r"\b(\d{1,2})\s*(?:ko|tarikh|tareekh)\b|\b(\d{1,2})(?:st|nd|rd|th)\b",
        text,
        re.IGNORECASE,
    ):
        day_num = int(m.group(1) or m.group(2))
        try:
            d = date(today.year, today.month, day_num)
            add_candidate(d, m.span(), d < today)
        except ValueError:
            add_candidate(None, m.span(), True)

    # 8. Vague or conflicting date phrases
    vague_match = VAGUE_DATE_RE.search(text)
    if vague_match:
        return None, [vague_match.span()], True

    if not candidates:
        return None, [], False

    distinct_dates = {c[0] for c in candidates if c[0] is not None}
    if len(candidates) > 1 and len(distinct_dates) != 1:
        return None, [c[1] for c in candidates], True
    if any(c[2] or c[0] is None for c in candidates):
        return None, [c[1] for c in candidates], True

    return candidates[0][0], [c[1] for c in candidates], False


def _apply_meridiem(hour: int, minute: int, cue: str | None) -> time | None:
    if minute < 0 or minute > 59 or hour < 0 or hour > 23:
        return None

    if cue is None:
        # 24-hour clock (>= 13) is unambiguous; 00:xx (midnight) or 1..12 without cue is ambiguous.
        if hour == 0 or 1 <= hour <= 12:
            return None
        return time(hour, minute)

    c = cue.lower().replace(".", "")
    is_am = c in {"am", "subah", "subha", "savere", "morning", "mrng"}
    is_afternoon = c in {"dopahar", "dopeher", "afternoon", "aft"}
    is_evening_pm = c in {"pm", "shaam", "sham", "evening", "eve", "evng"}
    is_night = c in {"raat", "rat", "night"}

    if is_am:
        if hour >= 12:
            return None
        return time(hour, minute)

    if is_afternoon:
        if hour > 12 or hour == 0:
            return None
        resolved_hour = 12 if hour == 12 else (hour + 12 if hour < 7 else hour)
        return time(resolved_hour, minute)

    if is_evening_pm:
        if hour > 12 or hour == 0:
            return None
        if hour == 12 and c != "pm":
            return None
        resolved_hour = 12 if hour == 12 else hour + 12
        return time(resolved_hour, minute)

    if is_night:
        # "raat 12" and "raat 1..5" are midnight/after-midnight and ambiguous -> never guess noon or PM.
        if hour == 12 or hour < 6 or hour > 11:
            return None
        return time(hour + 12, minute)

    return None


def _resolve_cues(hour: int, minute: int, *cues: str | None) -> time | None:
    active = [c for c in cues if c]
    if not active:
        return _apply_meridiem(hour, minute, None)
    resolved: time | None = None
    for cue in active:
        t = _apply_meridiem(hour, minute, cue)
        if t is None:
            return None
        if resolved is not None and t != resolved:
            return None
        resolved = t
    return resolved


def _extract_time(text: str) -> tuple[time | None, list[tuple[int, int]], bool]:
    """Return (resolved_time, consumed_spans, ambiguous_or_invalid)."""
    win_match = TIME_WINDOW_RE.search(text)
    if win_match:
        return None, [win_match.span()], True

    matches: list[tuple[time | None, tuple[int, int], bool]] = []

    def add_match(t: time | None, span: tuple[int, int], bad: bool = False) -> None:
        for _, existing, _ in matches:
            if span[0] < existing[1] and span[1] > existing[0]:
                return
        matches.append((t, span, bad))

    # 0. Explicit "midnight" is ambiguous around date boundaries.
    for m in re.finditer(r"\bmidnight\b", text, re.IGNORECASE):
        add_match(None, m.span(), True)

    # 1. Hinglish half-hour words without digits: "dhai" (2:30), "dedh" (1:30)
    for m in re.finditer(
        rf"\b(?:({PREFIX_CUES})\s+(?:ko\s+)?)?(dhai|dhaai|dhaaee|dedh|ded)\b"
        rf"(?:\s*(?:baje\s*)?({SUFFIX_CUES})|\s*baje)?(?:\s+({PREFIX_CUES}))?(?!\w)",
        text,
        re.IGNORECASE,
    ):
        word = m.group(2).lower()
        base_hour = 2 if word.startswith("dh") else 1
        t = _resolve_cues(base_hour, 30, m.group(1), m.group(3), m.group(4))
        add_match(t, m.span(), t is None)

    # 2. Hinglish fractional hours with digits: "saade 8", "sadhe 6", "pauney 7", "sava 6"
    for m in re.finditer(
        rf"\b(?:({PREFIX_CUES})\s+(?:ko\s+)?)?"
        rf"(sadhe|saadhe|saade|sade|sava|sawa|paune|pauney|pone)\s+(\d{{1,2}})"
        rf"(?:\s*(?:baje\s*)?({SUFFIX_CUES})|\s*baje)?(?:\s+({PREFIX_CUES}))?(?!\w)",
        text,
        re.IGNORECASE,
    ):
        frac = m.group(2).lower()
        base_hour = int(m.group(3))
        if frac in {"sadhe", "saadhe", "saade", "sade"}:
            minute = 30
        elif frac in {"sava", "sawa"}:
            minute = 15
        else:  # paune / pauney / pone
            minute = 45
            base_hour = 12 if base_hour == 1 else base_hour - 1
        t = _resolve_cues(base_hour, minute, m.group(1), m.group(4), m.group(5))
        add_match(t, m.span(), t is None)

    # 3. Colon times: "[cue] HH:MM [baje] [cue]" (matched before prefix-hour so "6:30 pm" is atomic)
    for m in re.finditer(
        rf"\b(?:({PREFIX_CUES})\s+(?:ko\s+|ke\s+)?)?(\d{{1,2}}):(\d{{2}})"
        rf"(?:\s*(?:baje\s*)?({SUFFIX_CUES})|\s*baje|\s*o'?clock)?(?:\s+({PREFIX_CUES}))?(?!\w)",
        text,
        re.IGNORECASE,
    ):
        hour = int(m.group(2))
        minute = int(m.group(3))
        t = _resolve_cues(hour, minute, m.group(1), m.group(4), m.group(5))
        add_match(t, m.span(), t is None)

    # 4. Hour with explicit suffix cue / baje / o'clock: "[cue] HH am/pm/baje [cue]"
    for m in re.finditer(
        rf"\b(?:({PREFIX_CUES})\s+(?:ko\s+|ke\s+)?)?(\d{{1,2}})\s*"
        rf"(?:baje\s*({SUFFIX_CUES})?|({SUFFIX_CUES})|o'?clock)(?!\w)",
        text,
        re.IGNORECASE,
    ):
        hour = int(m.group(2))
        t = _resolve_cues(hour, 0, m.group(1), m.group(3), m.group(4))
        add_match(t, m.span(), t is None)

    # 5. Prefix cue + bare hour: "subah 10", "shaam 6", "evening 6" (never matches am/pm before a digit)
    for m in re.finditer(
        rf"\b({PREFIX_CUES})\s+(?:ko\s+|ke\s+)?(\d{{1,2}})(?!\w)",
        text,
        re.IGNORECASE,
    ):
        t = _apply_meridiem(int(m.group(2)), 0, m.group(1))
        add_match(t, m.span(), t is None)

    if matches:
        if len(matches) > 1 or any(m[2] or m[0] is None for m in matches):
            return None, [m[1] for m in matches], True
        return matches[0][0], [matches[0][1]], False

    vague_time = VAGUE_TIME_WORD_RE.search(text)
    if vague_time:
        return None, [vague_time.span()], True

    return None, [], False


def parse_order_text(text: str, now: datetime) -> ParsedOrder:
    """Parse an English or Hinglish order message into structured BakeSlot fields."""
    now_ist = to_ist(now)
    today_ist = now_ist.date()

    product, product_spans, product_score, multiple_products, plural_invalid, matched_products = (
        _find_products(text)
    )

    unit_masks = [m.span() for m in UNIT_PHRASE_RE.finditer(text)]
    non_dt_masks = [*unit_masks]
    non_dt_masks.extend(m.span() for m in MILESTONE_ORDINAL_RE.finditer(text))
    non_dt_masks.extend(m.span() for m in PHONE_RE.finditer(text))

    text_for_date = _strip_spans(text, [*product_spans, *non_dt_masks])
    parsed_date, date_spans, date_ambiguous = _extract_date(text_for_date, today_ist)

    text_for_time = _strip_spans(text_for_date, date_spans)
    parsed_time, time_spans, time_ambiguous = _extract_time(text_for_time)

    qty_num_invalid, qty_spans = _extract_quantity(
        text,
        matched_products,
        [*unit_masks, *date_spans, *time_spans],
    )
    quantity_invalid = plural_invalid or qty_num_invalid

    consumed_spans: list[tuple[int, int]] = [*product_spans, *qty_spans, *date_spans, *time_spans]
    customisation = _clean_customisation(_strip_spans(text, consumed_spans))

    missing: list[str] = []
    if product is None:
        missing.append("product")
    if quantity_invalid:
        missing.append("quantity")

    due_iso: str | None = None
    time_past = False

    if parsed_date is None:
        missing.append("date")
    if parsed_time is None:
        missing.append("time")

    if parsed_date is not None and parsed_time is not None:
        due_dt = datetime.combine(parsed_date, parsed_time, tzinfo=IST)
        if due_dt <= now_ist:
            time_past = True
            if parsed_date < today_ist:
                missing.append("date")
            else:
                missing.append("time")
        else:
            due_iso = due_dt.isoformat()

    score = product_score
    if parsed_date is not None and not (time_past and parsed_date < today_ist):
        score += 0.30
    if parsed_time is not None and not (time_past and parsed_date == today_ist):
        score += 0.35
    if date_ambiguous or time_ambiguous or time_past:
        score = max(0.0, score - 0.10)
    if multiple_products or quantity_invalid:
        score = min(score, 0.40)

    confidence = round(min(1.0, max(0.0, score)), 2)

    return ParsedOrder(
        product=product,
        due=due_iso,
        customisation=customisation,
        confidence=confidence,
        missing=missing,
    )
