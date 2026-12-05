"""Repeating calendar events.

A repeating event is ONE calendar_events row whose `recurrence` column says
how it repeats; its starts_at/ends_at are the first occurrence. Reads expand
the row into the occurrences that fall in the window asked for, so the Week,
Day and Month views, the deadlines list and the revision planner all see a
weekly lecture as the thirteen lectures it is without thirteen rows existing.

  recurrence = {
    "freq":       "daily" | "weekly" | "monthly" | "yearly",
    "interval":   1..99            every n days / weeks / months / years
    "until":      "YYYY-MM-DD"     last day an occurrence may fall on, or null
    "tz":         "Asia/Singapore" the zone the repeat is counted in
    "exceptions": ["YYYY-MM-DD"]   days an occurrence is skipped (recess week,
                                    a lab that only runs in odd weeks, one the
                                    student deleted on its own)
  }

Steps are counted in wall-clock time in `tz`, not in UTC: a 9am lecture stays
at 9am, and a monthly event on the 1st stays on the 1st even when that 1st
starts the previous day in UTC. A monthly event on the 31st skips the months
without one, and a yearly one on 29 February the years without it, as
Google's RRULE does, so the two calendars agree.

Each expanded occurrence carries `occurrence_start` (its own start, ISO UTC):
that is how the browser names one occurrence when it moves or deletes it.
"""

from __future__ import annotations

import calendar as _calendar
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

FREQUENCIES = ("daily", "weekly", "monthly", "yearly")
MAX_INTERVAL = 99
MAX_EXCEPTIONS = 400
DEFAULT_TZ = "Asia/Singapore"
# A runaway rule (daily, no end, read over a year) stops here.
MAX_OCCURRENCES = 2000


class InvalidRecurrence(ValueError):
    """The message is shown to the student as is."""


def _parse_day(value, field: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise InvalidRecurrence(f"'{field}' must be a date, YYYY-MM-DD") from None


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TZ)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TZ)


def clean(value, existing: dict | None = None) -> dict | None:
    """A request's `recurrence` -> the stored form, or None for "does not repeat".

    Exceptions the request leaves out are kept from `existing`: changing a
    weekly class to fortnightly in the event dialog must not bring back the
    recess-week lecture.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise InvalidRecurrence("'recurrence' must be an object or null")
    freq = value.get("freq")
    if freq not in FREQUENCIES:
        raise InvalidRecurrence(f"'recurrence.freq' must be one of: {', '.join(FREQUENCIES)}")
    interval = value.get("interval", 1)
    if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= MAX_INTERVAL:
        raise InvalidRecurrence(f"'recurrence.interval' must be a whole number from 1 to {MAX_INTERVAL}")
    until = value.get("until")
    until = _parse_day(until, "recurrence.until").isoformat() if until else None
    tz = value.get("tz") or (existing or {}).get("tz") or DEFAULT_TZ
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise InvalidRecurrence("'recurrence.tz' is not a known time zone") from None
    if "exceptions" in value:
        raw = value.get("exceptions") or []
        if not isinstance(raw, list):
            raise InvalidRecurrence("'recurrence.exceptions' must be a list of dates")
        exceptions = sorted({_parse_day(d, "recurrence.exceptions").isoformat() for d in raw})
    else:
        exceptions = list((existing or {}).get("exceptions") or [])
    if len(exceptions) > MAX_EXCEPTIONS:
        raise InvalidRecurrence("Too many skipped dates")
    return {"freq": freq, "interval": interval, "until": until, "tz": tz, "exceptions": exceptions}


def _instant(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value)
    text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _add_months(local: datetime, months: int) -> datetime | None:
    """`local` moved by whole months, or None when that month has no such day."""
    total = local.month - 1 + months
    year, month = local.year + total // 12, total % 12 + 1
    if local.day > _calendar.monthrange(year, month)[1]:
        return None
    return local.replace(year=year, month=month)


def _step(local: datetime, rule: dict, n: int) -> datetime | None:
    """The n-th occurrence's local start, counted from the first."""
    every = rule["interval"] * n
    freq = rule["freq"]
    if freq == "daily":
        return local + timedelta(days=every)
    if freq == "weekly":
        return local + timedelta(weeks=every)
    if freq == "monthly":
        return _add_months(local, every)
    return _add_months(local, 12 * every)


def occurrences(row: dict, start: datetime, end: datetime) -> list[dict]:
    """The row's occurrences overlapping [start, end), each a copy of the row
    with its own starts_at, ends_at and occurrence_start. A row that does not
    repeat comes back as itself, if it overlaps."""
    first = _instant(row["starts_at"])
    duration = _instant(row["ends_at"]) - first
    rule = row.get("recurrence")
    if not rule:
        if first < end and first + duration > start:
            return [{**row, "occurrence_start": None}]
        return []

    tz = zone(rule.get("tz"))
    # Naive wall-clock time, so stepping never crosses a DST jump in UTC.
    local = first.astimezone(tz).replace(tzinfo=None)
    until = date.fromisoformat(rule["until"]) if rule.get("until") else None
    skipped = set(rule.get("exceptions") or [])

    # Daily and weekly steps are fixed lengths, so jump straight to the window
    # instead of walking a year of lectures to reach next week.
    n = 0
    if rule["freq"] in ("daily", "weekly"):
        step = timedelta(days=rule["interval"] * (7 if rule["freq"] == "weekly" else 1))
        gap = (start - duration) - first
        if gap > step:
            n = gap // step - 1

    out = []
    for n in range(n, n + MAX_OCCURRENCES * 10):
        moved = _step(local, rule, n)
        if moved is None:  # a 31st in a 30-day month: skipped, not shifted
            continue
        if until and moved.date() > until:
            break
        occ_start = moved.replace(tzinfo=tz).astimezone(timezone.utc)
        if occ_start >= end:
            break
        if occ_start + duration <= start or moved.date().isoformat() in skipped:
            continue
        out.append(
            {
                **row,
                "starts_at": occ_start.isoformat(),
                "ends_at": (occ_start + duration).isoformat(),
                "occurrence_start": occ_start.isoformat(),
            }
        )
        if len(out) >= MAX_OCCURRENCES:
            break
    return out


def expand(rows: list[dict], start: datetime, end: datetime) -> list[dict]:
    """Every occurrence of `rows` in [start, end), in start order."""
    out = [occ for row in rows for occ in occurrences(row, start, end)]
    out.sort(key=lambda e: _instant(e["starts_at"]))
    return out


def local_day(rule: dict, instant) -> str:
    """The day, in the rule's zone, an occurrence starting at `instant` is on."""
    return _instant(instant).astimezone(zone(rule.get("tz"))).date().isoformat()


def shift_exceptions(rule: dict, old_start, new_start) -> dict:
    """The rule with its skipped days moved as far as the series moved, so a
    class dragged from Monday to Tuesday still skips recess week."""
    days = (date.fromisoformat(local_day(rule, new_start)) - date.fromisoformat(local_day(rule, old_start))).days
    if not days or not rule.get("exceptions"):
        return rule
    moved = [(date.fromisoformat(d) + timedelta(days=days)).isoformat() for d in rule["exceptions"]]
    return {**rule, "exceptions": sorted(moved)}


# -- Google ----------------------------------------------------------------


def to_rrule(row: dict) -> list[str]:
    """Google's `recurrence` lines for the row: one RRULE, and one EXDATE per
    skipped day. [] for a row that does not repeat."""
    rule = row.get("recurrence")
    if not rule:
        return []
    tz = zone(rule.get("tz"))
    first_local = _instant(row["starts_at"]).astimezone(tz)
    parts = [f"FREQ={rule['freq'].upper()}"]
    if rule.get("interval", 1) != 1:
        parts.append(f"INTERVAL={rule['interval']}")
    if rule.get("until"):
        until = date.fromisoformat(rule["until"])
        if row.get("all_day"):
            parts.append(f"UNTIL={until:%Y%m%d}")
        else:
            # Inclusive of the whole last day, given in UTC as RFC 5545
            # requires alongside a zoned start.
            last = datetime.combine(until, datetime.max.time().replace(microsecond=0), tz)
            parts.append(f"UNTIL={last.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}")
    lines = ["RRULE:" + ";".join(parts)]
    for day in rule.get("exceptions") or []:
        skipped = date.fromisoformat(day)
        if row.get("all_day"):
            lines.append(f"EXDATE;VALUE=DATE:{skipped:%Y%m%d}")
        else:
            at = datetime.combine(skipped, first_local.time())
            lines.append(f"EXDATE;TZID={tz.key}:{at:%Y%m%dT%H%M%S}")
    return lines
