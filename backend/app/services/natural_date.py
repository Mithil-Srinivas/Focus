"""Deterministic natural-language due date & time parsing (fallback for ClickUp).

Todoist uses its own native Quick Add endpoint (/api/v1/tasks/quick) directly.
ClickUp API v2 has no due_string parser, so this helper parses trailing phrases like:
- "homework today"
- "assignment tom at 7 pm"
- "quiz tomorrow 14:30"
- "lab on friday at 9:30am"
- "call at 5pm"
- "exam dec 30 at 10 am"
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

_WEEKDAYS: dict[str, int] = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_MONTHS: dict[str, int] = {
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

_WEEKDAY_ALT = "|".join(sorted(_WEEKDAYS.keys(), key=len, reverse=True))
_MONTH_ALT = "|".join(sorted(_MONTHS.keys(), key=len, reverse=True))

_TIME_RE = re.compile(
    r"(?:^|\s)(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$",
    re.IGNORECASE,
)

_DATE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("in_days", re.compile(r"(?:^|\s)(?:due\s+)?in\s+(\d{1,3})\s+(day|days|week|weeks)\s*$", re.IGNORECASE)),
    ("next_week", re.compile(r"(?:^|\s)(?:due\s+)?next\s+week\s*$", re.IGNORECASE)),
    ("today", re.compile(r"(?:^|\s)(?:due\s+|by\s+)?(today|tod)\s*$", re.IGNORECASE)),
    ("tomorrow", re.compile(r"(?:^|\s)(?:due\s+|by\s+)?(tomorrow|tom|tmr)\s*$", re.IGNORECASE)),
    (
        "month_day",
        re.compile(
            rf"(?:^|\s)(?:due\s+|on\s+|by\s+)?({_MONTH_ALT})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "day_month",
        re.compile(
            rf"(?:^|\s)(?:due\s+|on\s+|by\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_ALT})\.?\s*$",
            re.IGNORECASE,
        ),
    ),
    (
        "weekday",
        re.compile(
            rf"(?:^|\s)(?:due\s+|on\s+|by\s+)?(?:(next|this)\s+)?({_WEEKDAY_ALT})\s*$",
            re.IGNORECASE,
        ),
    ),
]


@dataclass(frozen=True)
class ParsedNaturalDate:
    cleaned_title: str
    due_date: str  # YYYY-MM-DD
    due_datetime: datetime | None  # UTC when time was explicitly provided
    matched_text: str


def _safe_month_day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _extract_trailing_time(text: str) -> tuple[str, time | None, str]:
    """Extract an optional trailing time like 'at 7 pm', '14:30', or '9:30am'."""
    match = _TIME_RE.search(text)
    if not match:
        return text, None, ""

    matched = match.group(0).strip()
    hour = int(match.group(1))
    minute_str = match.group(2)
    meridiem = (match.group(3) or "").lower()

    # Avoid false positives on bare trailing numbers like "Read chapter 4"
    # (require either "at", ":mm", or "am"/"pm").
    has_at = re.match(r"^at\s+", matched, re.IGNORECASE) is not None
    if not has_at and minute_str is None and not meridiem:
        return text, None, ""

    minute = int(minute_str) if minute_str is not None else 0
    if minute < 0 or minute > 59:
        return text, None, ""

    if meridiem:
        if hour < 1 or hour > 12:
            return text, None, ""
        if meridiem == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    else:
        if hour < 0 or hour > 23:
            return text, None, ""

    remainder = text[: match.start()].strip(" -–—,:")
    return remainder, time(hour=hour, minute=minute), matched


def _extract_trailing_date(text: str, reference_date: date) -> tuple[str, date | None, str]:
    for kind, pattern in _DATE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue

        cleaned = text[: match.start()].strip(" -–—,:")
        target: date | None = None

        if kind == "today":
            target = reference_date
        elif kind == "tomorrow":
            target = reference_date + timedelta(days=1)
        elif kind == "next_week":
            target = reference_date + timedelta(days=7)
        elif kind == "in_days":
            amount = int(match.group(1))
            unit = match.group(2).lower()
            days = amount * 7 if unit.startswith("week") else amount
            target = reference_date + timedelta(days=days)
        elif kind == "weekday":
            modifier = (match.group(1) or "").lower()
            wd = _WEEKDAYS[match.group(2).lower()]
            delta = (wd - reference_date.weekday()) % 7
            if delta == 0:
                delta = 7
            elif modifier == "next" and delta < 7:
                delta += 7
            if modifier == "next" and delta > 13:
                delta -= 7
            target = reference_date + timedelta(days=delta)
        elif kind == "month_day":
            month = _MONTHS[match.group(1).lower()]
            day = int(match.group(2))
            candidate = _safe_month_day(reference_date.year, month, day)
            if candidate is None:
                continue
            if candidate < reference_date:
                candidate = _safe_month_day(reference_date.year + 1, month, day)
            target = candidate
        elif kind == "day_month":
            day = int(match.group(1))
            month = _MONTHS[match.group(2).lower()]
            candidate = _safe_month_day(reference_date.year, month, day)
            if candidate is None:
                continue
            if candidate < reference_date:
                candidate = _safe_month_day(reference_date.year + 1, month, day)
            target = candidate

        if target is not None:
            return cleaned, target, match.group(0).strip()

    return text, None, ""


def parse_natural_due_date(
    title: str,
    reference_date: date,
    *,
    tz: ZoneInfo | None = None,
    now_local: datetime | None = None,
) -> ParsedNaturalDate | None:
    """Extract trailing natural-language due date and/or time from a task title.

    Returns None if nothing matched or if stripping the match would leave an empty title.
    """
    raw = title.strip()
    if not raw:
        return None

    # 1. Strip optional trailing time first ("assignment tom at 7 pm" -> "assignment tom" + 19:00)
    after_time, parsed_time, time_text = _extract_trailing_time(raw)

    # 2. Strip optional trailing date from remainder
    cleaned, parsed_date, date_text = _extract_trailing_date(after_time, reference_date)

    if parsed_date is None and parsed_time is None:
        return None

    if not cleaned:
        return None

    if parsed_date is None and parsed_time is not None:
        # Time-only phrase like "call at 5pm": today if still upcoming, else tomorrow.
        effective_tz = tz or ZoneInfo("UTC")
        ref_now = now_local or datetime.now(timezone.utc).astimezone(effective_tz)
        candidate_dt = datetime.combine(reference_date, parsed_time, tzinfo=effective_tz)
        if candidate_dt <= ref_now:
            parsed_date = reference_date + timedelta(days=1)
        else:
            parsed_date = reference_date

    assert parsed_date is not None
    due_datetime_utc: datetime | None = None
    if parsed_time is not None:
        effective_tz = tz or ZoneInfo("UTC")
        local_dt = datetime.combine(parsed_date, parsed_time, tzinfo=effective_tz)
        due_datetime_utc = local_dt.astimezone(timezone.utc)

    matched_parts = [p for p in (date_text, time_text) if p]
    return ParsedNaturalDate(
        cleaned_title=cleaned,
        due_date=parsed_date.isoformat(),
        due_datetime=due_datetime_utc,
        matched_text=" ".join(matched_parts),
    )
