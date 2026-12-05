"""Focus sessions and the mascot that grows from them: the arithmetic.

The top bar's focus timer writes a focus_sessions row per block
(routes/focus.py). This module is the part with no database in it: how long
a block has run, when it has finished, and what the blocks add up to --
study time per day, the mascot's XP and level, and whether it is sleepy.

Time is the server's. A running block counts from `resumed_at`; pausing or
ending it banks that stretch into `focused_seconds`. A block never counts for
more than its planned length, so leaving a tab open overnight is one block.

XP is earned only by finished blocks, one per planned minute; a block given
up earns nothing and costs GIVE_UP_XP (its minutes still count as study
time). XP never drops below zero. A block given up after the last finished
one leaves the mascot sleepy until the next one is finished.

Finished blocks also earn coins, spent in the mascot shop (shop.py): one per
COIN_MINUTES planned minutes plus FINISH_BONUS_COINS, so 25 minutes is 7.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

LIVE = ("running", "paused")
# The client's countdown and the server's clock never agree to the second.
FINISH_GRACE_SECONDS = 15
# A start and an immediate reset is a misclick, not a block given up.
MIN_ABANDON_SECONDS = 60
HISTORY_DAYS = 14
GIVE_UP_XP = 10
COIN_MINUTES = 5
FINISH_BONUS_COINS = 2


def parse_instant(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value)
    text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def planned_seconds(row: dict) -> int:
    return int(row["planned_minutes"]) * 60


def focused_seconds(row: dict, now: datetime) -> int:
    """Seconds focused so far, the running stretch included, capped at the plan."""
    total = int(row.get("focused_seconds") or 0)
    if row.get("status") == "running" and row.get("resumed_at"):
        total += max(0, int((now - parse_instant(row["resumed_at"])).total_seconds()))
    return min(total, planned_seconds(row))


def remaining_seconds(row: dict, now: datetime) -> int:
    return planned_seconds(row) - focused_seconds(row, now)


def finished_at(row: dict, now: datetime) -> datetime | None:
    """When a running block reached its full length, if it has by `now`."""
    if row.get("status") != "running" or not row.get("resumed_at"):
        return None
    left = planned_seconds(row) - int(row.get("focused_seconds") or 0)
    done = parse_instant(row["resumed_at"]) + timedelta(seconds=max(0, left))
    return done if done <= now else None


def public(row: dict, now: datetime) -> dict:
    """A session as the browser sees it. `ends_at` is when a running block will
    finish, so a countdown can be drawn without asking again every second."""
    out = {
        "session_id": row["session_id"],
        "module_id": row.get("module_id"),
        "planned_minutes": row["planned_minutes"],
        "status": row["status"],
        "started_at": row.get("started_at"),
        "ended_at": row.get("ended_at"),
        "focused_seconds": focused_seconds(row, now),
        "remaining_seconds": remaining_seconds(row, now),
        "ends_at": None,
    }
    if row["status"] == "running":
        out["ends_at"] = (now + timedelta(seconds=out["remaining_seconds"])).isoformat()
    return out


# -- levels -----------------------------------------------------------------


def level_floor(level: int) -> int:
    """XP needed to reach `level`: 0, 60, 180, 360, 600 ... (30 * L * (L - 1)),
    so each level takes one more hour of finished blocks than the last."""
    return 30 * level * (level - 1)


def level_for(xp: int) -> dict:
    level = 1
    while level_floor(level + 1) <= xp:
        level += 1
    return {
        "level": level,
        "xp": xp,
        "level_xp": level_floor(level),
        "next_level_xp": level_floor(level + 1),
    }


# -- stats ------------------------------------------------------------------


def local_day(instant: datetime, tz_offset: int) -> date:
    return (instant.astimezone(timezone.utc) + timedelta(minutes=tz_offset)).date()


def coins_for(row: dict) -> int:
    """Coins a finished block earns."""
    return int(row["planned_minutes"]) // COIN_MINUTES + FINISH_BONUS_COINS


def stats(
    rows: list[dict], now: datetime, tz_offset: int, module_codes: dict[str, str], coins_spent: int = 0
) -> dict:
    """Everything the Focus page and the mascot show, from every session.

    A block's minutes fall on the local day it started. Minutes are whole
    minutes of the seconds summed, so ten 30-second false starts are not five
    minutes of study.
    """
    today = local_day(now, tz_offset)
    week_start = today - timedelta(days=today.weekday())
    history = [today - timedelta(days=n) for n in range(HISTORY_DAYS - 1, -1, -1)]
    per_day: dict[date, int] = {}
    per_module: dict[str | None, int] = {}
    total = xp = completed_today = coins = 0
    last_completed: datetime | None = None
    last_abandoned: datetime | None = None

    for row in rows:
        seconds = focused_seconds(row, now)
        day = local_day(parse_instant(row["started_at"]), tz_offset)
        per_day[day] = per_day.get(day, 0) + seconds
        total += seconds
        if day >= week_start:
            key = row.get("module_id")
            per_module[key] = per_module.get(key, 0) + seconds
        ended = parse_instant(row["ended_at"]) if row.get("ended_at") else None
        if row["status"] == "completed":
            xp += int(row["planned_minutes"])
            coins += coins_for(row)
            if day == today:
                completed_today += 1
            if ended and (last_completed is None or ended > last_completed):
                last_completed = ended
        elif row["status"] == "abandoned":
            xp -= GIVE_UP_XP
            if ended and (last_abandoned is None or ended > last_abandoned):
                last_abandoned = ended

    sleepy = bool(
        last_abandoned
        and local_day(last_abandoned, tz_offset) == today
        and (last_completed is None or last_abandoned > last_completed)
    )
    return {
        "today_minutes": per_day.get(today, 0) // 60,
        "week_minutes": sum(s for d, s in per_day.items() if d >= week_start) // 60,
        "total_minutes": total // 60,
        "completed_today": completed_today,
        "days": [{"date": d.isoformat(), "minutes": per_day.get(d, 0) // 60} for d in history],
        "modules": sorted(
            (
                {"module_id": mid, "module_code": module_codes.get(mid or "", "") if mid else "", "minutes": s // 60}
                for mid, s in per_module.items()
                if s >= 60
            ),
            key=lambda m: -m["minutes"],
        ),
        "mascot": {**level_for(max(0, xp)), "sleepy": sleepy},
        "coins": {"earned": coins, "spent": coins_spent, "balance": max(0, coins - coins_spent)},
    }
