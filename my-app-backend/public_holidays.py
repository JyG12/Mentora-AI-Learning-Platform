"""Singapore public holidays, kept up to date by themselves.

The Ministry of Manpower publishes the holidays on data.gov.sg, one dataset
per year plus a consolidated one covering every year so far, observed days
included ("Chinese New Year (Observed)" on the Monday after a Sunday). When a
new year is announced it appears there, so refreshing from it once a week is
all it takes for the calendar to show next year's holidays: no PDF, no upload.

    data.gov.sg (MOM, consolidated) -> public_holidays -> GET /api/academic-calendar

ensure_fresh() is called when the calendar is read. It refetches at most once
a week (and at most once an hour per server process, so a busy morning does
not hammer data.gov.sg), and a failed fetch is logged and the stored list
used, so the calendar never waits on or breaks because of data.gov.sg.

Schema: migrations/20261014000000_public_holidays.sql.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta, timezone

import requests

from supabase_client import get_supabase_admin

log = logging.getLogger(__name__)

# "Singapore Public Holidays (consolidated)", managed by the Ministry of Manpower.
DATASET = "d_8ef23381f9417e4d4254ee8b4dcdb176"
URL = "https://data.gov.sg/api/action/datastore_search"
SOURCE = "data.gov.sg (Ministry of Manpower)"
PAGE = 500
TIMEOUT_SECONDS = 8
REFRESH_EVERY = timedelta(days=7)
RETRY_AFTER_SECONDS = 3600

_last_attempt = 0.0


def parse(records: list[dict]) -> list[dict]:
    """data.gov.sg rows {date, day, holiday} -> [{date, name}], tidied.

    Names come as published apart from typographic quotes ("New Year’s Day")
    and stray spaces; rows without a readable date or name are skipped."""
    out: dict[tuple[str, str], dict] = {}
    for r in records:
        day = str(r.get("date") or "").strip()[:10]
        name = re.sub(r"\s+", " ", str(r.get("holiday") or "")).strip().replace("’", "'")
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        if name:
            out[(day, name)] = {"date": day, "name": name}
    return sorted(out.values(), key=lambda h: (h["date"], h["name"]))


def fetch() -> list[dict]:
    """Every holiday in the consolidated dataset. Raises on any failure."""
    records: list[dict] = []
    offset = 0
    while True:
        resp = requests.get(
            URL, params={"resource_id": DATASET, "limit": PAGE, "offset": offset}, timeout=TIMEOUT_SECONDS
        )
        resp.raise_for_status()
        result = resp.json().get("result") or {}
        page = result.get("records") or []
        records += page
        offset += len(page)
        if not page or offset >= int(result.get("total") or 0):
            break
    holidays = parse(records)
    if not holidays:
        raise ValueError("data.gov.sg returned no public holidays")
    return holidays


def sync() -> int:
    """Fetch and store the holidays. Returns how many there are. Raises."""
    holidays = fetch()
    now = datetime.now(timezone.utc).isoformat()
    get_supabase_admin().table("public_holidays").upsert(
        [{"holiday_date": h["date"], "name": h["name"], "source": SOURCE, "fetched_at": now} for h in holidays],
        on_conflict="holiday_date,name",
    ).execute()
    return len(holidays)


def _stale() -> bool:
    rows = (
        get_supabase_admin()
        .table("public_holidays")
        .select("fetched_at")
        .order("fetched_at", desc=True)
        .limit(1)
        .execute()
        .data
    )
    if not rows:
        return True
    fetched = datetime.fromisoformat(str(rows[0]["fetched_at"]).replace("Z", "+00:00"))
    return datetime.now(timezone.utc) - fetched > REFRESH_EVERY


def ensure_fresh() -> None:
    """Refresh from data.gov.sg when the stored list is a week old. Never raises."""
    global _last_attempt
    if time.monotonic() - _last_attempt < RETRY_AFTER_SECONDS and _last_attempt:
        return
    _last_attempt = time.monotonic()
    try:
        if _stale():
            log.info("Refreshed %d public holidays from data.gov.sg", sync())
    except Exception:  # noqa: BLE001 - the stored list will do
        log.exception("Could not refresh public holidays; using the stored ones")


def stored() -> list[dict]:
    """[{date, name}] from the table, oldest first. [] if it cannot be read."""
    try:
        rows = (
            get_supabase_admin()
            .table("public_holidays")
            .select("holiday_date, name")
            .order("holiday_date")
            .execute()
            .data
        )
    except Exception:  # noqa: BLE001 - e.g. before the migration has run
        log.exception("Could not read public holidays")
        return []
    return [{"date": r["holiday_date"], "name": r["name"]} for r in rows]
