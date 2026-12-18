"""Free, rule-based English and Hinglish order text parser for BakeSlot."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from bakeslot.models import IST, to_ist

# Ordered from most specific to generic so multi-word phrases win over single flavour words.
PRODUCT_PATTERNS: tuple[tuple[re.Pattern[str], str, float], ...] = (
    (re.compile(r"\bred\s*velvet\s+cake\b", re.IGNORECASE), "red velvet cake", 0.35),
    (re.compile(r"\bchocolate\s+cake\b", re.IGNORECASE), "chocolate cake", 0.35),
    (re.compile(r"\bchoc(?:o)?\s+cake\b", re.IGNORECASE), "chocolate cake", 0.35),
    (re.compile(r"\bvanilla\s+cake\b", re.IGNORECASE), "vanilla cake", 0.35),
    (re.compile(r"\b(?:classic|plain)\s+cake\b", re.IGNORECASE), "cake", 0.30),
    (re.compile(r"\bred\s*velvet\b", re.IGNORECASE), "red velvet cake", 0.35),
    (re.compile(r"\b(?:chocolate|choco)\b", re.IGNORECASE), "chocolate cake", 0.30),
    (re.compile(r"\bvanilla\b", re.IGNORECASE), "vanilla cake", 0.30),
    (re.compile(r"\bcake\b", re.IGNORECASE), "cake", 0.25),
)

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

AM_CUES = r"(?:a\.?m\.?|subah|subha|savere|morning|mrng)"
PM_CUES = r"(?:p\.?m\.?|shaam|sham|evening|eve|evng|raat|rat|night|dopahar|dopeher|afternoon|aft)"
ANY_CUE = rf"(?:{AM_CUES}|{PM_CUES})"

MONTH_NAMES_RE = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))

VAGUE_DATE_RE = re.compile(
    r"\b(?:next\s+week|this\s+week|is\s+hafte|agle\s+hafte|weekend|this\s+weekend|"
    r"sometime|kabhi|soon|jaldi|later|baad\s+mein|yesterday|beeta\s+kal|"
    r"(?:mon|tue|tues|wed|thu|thurs|fri|sat|sun)(?:day)?|"
    r"somwar|mangalwar|budhwar|guruwar|shukrawar|shaniwar|raviwar)\b",
    re.IGNORECASE,
)

TIME_WINDOW_RE = re.compile(
    r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)?\s*(?:to|-|or|ya)\s*"
    r"\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|baje)?\b",
    re.IGNORECASE,
)

VAGUE_TIME_WORD_RE = re.compile(rf"\b{ANY_CUE}\b", re.IGNORECASE)

FILLER_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "at",
        "baje",
        "bhej",
        "bhejdena",
        "bhejo",
        "book",
        "chahiye",
        "chaiye",
        "deliver",
        "delivery",
        "do",
        "ek",
        "for",
        "hi",
        "hello",
        "in",
        "ka",
        "ke",
        "ki",
        "ko",
        "liye",
        "make",
        "me",
        "need",
        "on",
        "or",
        "order",
        "pe",
        "please",
        "plz",
        "pls",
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
        tokens = chunk.split()
        while tokens and tokens[0].lower().strip(".:;!?") in FILLER_WORDS:
            tokens.pop(0)
        while tokens and tokens[-1].lower().strip(".:;!?") in FILLER_WORDS:
            tokens.pop()
        if tokens:
            cleaned_chunks.append(" ".join(tokens))
    joined = ", ".join(cleaned_chunks).strip(" ,.:;-!?")
    return joined or None


def _extract_product(text: str) -> tuple[str | None, tuple[int, int] | None, float]:
    for pattern, canonical, score in PRODUCT_PATTERNS:
        match = pattern.search(text)
        if match:
            return canonical, match.span(), score
    return None, None, 0.0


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
        # Ignore candidates overlapping an already captured more-specific span.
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
        # If both <= 12 and no 4-digit year clue disambiguates, treat as ambiguous instead of guessing.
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

    # 6. Explicit Indian day marker without month: "24 ko", "24 tarikh", "24th"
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

    # 7. Vague or conflicting date phrases
    vague_match = VAGUE_DATE_RE.search(text)
    if vague_match:
        return None, [vague_match.span()], True

    if not candidates:
        return None, [], False

    # Conflicting distinct dates (e.g. "aaj ya kal") -> unclear, never guess.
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
        # 24-hour clock (>= 13 or 0) is unambiguous; 1..12 without cue is ambiguous.
        if 1 <= hour <= 12:
            return None
        return time(hour, minute)

    c = cue.lower().replace(".", "")
    is_am = c in {"am", "subah", "subha", "savere", "morning", "mrng"}
    is_afternoon = c in {"dopahar", "dopeher", "afternoon", "aft"}
    is_pm = c in {"pm", "shaam", "sham", "evening", "eve", "evng", "raat", "rat", "night"}

    if is_am:
        if hour > 12:
            return None
        resolved_hour = 0 if hour == 12 else hour
        return time(resolved_hour, minute)

    if is_afternoon:
        if hour > 12:
            return None
        resolved_hour = 12 if hour == 12 else (hour + 12 if hour < 7 else hour)
        return time(resolved_hour, minute)

    if is_pm:
        if hour > 12:
            return None
        resolved_hour = 12 if hour == 12 else hour + 12
        return time(resolved_hour, minute)

    return None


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

    # 1. Hinglish fractional hours: "sadhe 6 shaam", "shaam sadhe 6"
    for m in re.finditer(
        rf"\b(?:({ANY_CUE})\s+(?:ko\s+)?)?(sadhe|saadhe|sade|sava|sawa|paune)\s+(\d{{1,2}})(?:\s*baje)?(?:\s+({ANY_CUE}))?\b",
        text,
        re.IGNORECASE,
    ):
        cue = m.group(1) or m.group(4)
        frac = m.group(2).lower()
        base_hour = int(m.group(3))
        if frac in {"sadhe", "saadhe", "sade"}:
            minute = 30
        elif frac in {"sava", "sawa"}:
            minute = 15
        else:  # paune
            minute = 45
            base_hour = 12 if base_hour == 1 else base_hour - 1
        t = _apply_meridiem(base_hour, minute, cue)
        add_match(t, m.span(), t is None)

    # 2. Cue BEFORE time: "shaam 6 baje", "subah 10", "morning 10:30am", "raat ko 8:30 baje"
    for m in re.finditer(
        rf"\b({ANY_CUE})\s+(?:ko\s+|ke\s+)?(\d{{1,2}})(?::(\d{{2}}))?(?:\s*(?:a\.?m\.?|p\.?m\.?|baje))?(?!\w)",
        text,
        re.IGNORECASE,
    ):
        cue = m.group(1)
        hour = int(m.group(2))
        minute = int(m.group(3) or 0)
        t = _apply_meridiem(hour, minute, cue)
        add_match(t, m.span(), t is None)

    # 3. Time BEFORE cue or baje/o'clock: "7pm", "6:30 pm", "6 baje shaam", "18:00", "6 baje"
    for m in re.finditer(
        rf"\b(\d{{1,2}})(?::(\d{{2}}))?\s*(?:baje\s*({ANY_CUE})|({ANY_CUE})|baje|o'?clock)\b|\b(\d{{1,2}}):(\d{{2}})\b",
        text,
        re.IGNORECASE,
    ):
        if m.group(5) is not None:
            hour = int(m.group(5))
            minute = int(m.group(6))
            cue = None
        else:
            hour = int(m.group(1))
            minute = int(m.group(2) or 0)
            cue = m.group(3) or m.group(4)
        t = _apply_meridiem(hour, minute, cue)
        add_match(t, m.span(), t is None)

    if matches:
        if len(matches) > 1 or any(m[2] or m[0] is None for m in matches):
            return None, [m[1] for m in matches], True
        return matches[0][0], [matches[0][1]], False

    # Time-of-day word alone without an hour ("kal shaam") -> ambiguous/incomplete time
    vague_time = VAGUE_TIME_WORD_RE.search(text)
    if vague_time:
        return None, [vague_time.span()], True

    return None, [], False


def parse_order_text(text: str, now: datetime) -> ParsedOrder:
    """Parse an English or Hinglish order message into structured BakeSlot fields."""
    now_ist = to_ist(now)
    today_ist = now_ist.date()

    product, product_span, product_score = _extract_product(text)
    remaining_for_datetime = _strip_spans(text, [product_span] if product_span else [])

    # `_strip_spans` preserves exact character offsets, so all spans map directly onto `text`.
    parsed_date, date_spans, date_ambiguous = _extract_date(remaining_for_datetime, today_ist)
    remaining_after_date = _strip_spans(remaining_for_datetime, date_spans)
    parsed_time, time_spans, time_ambiguous = _extract_time(remaining_after_date)

    consumed_spans: list[tuple[int, int]] = []
    if product_span:
        consumed_spans.append(product_span)
    consumed_spans.extend(date_spans)
    consumed_spans.extend(time_spans)

    customisation = _clean_customisation(_strip_spans(text, consumed_spans))

    missing: list[str] = []
    if product is None:
        missing.append("product")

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

    confidence = round(min(1.0, max(0.0, score)), 2)

    return ParsedOrder(
        product=product,
        due=due_iso,
        customisation=customisation,
        confidence=confidence,
        missing=missing,
    )
