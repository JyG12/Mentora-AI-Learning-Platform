"""Friends: name#tags and what friends see of each other. The parts with no
database in it; routes/friends.py does the reading and writing.

A name#tag is how one student finds another: jayce#4821. The name is the
student's (2-20 letters, digits or underscores); the tag is four digits picked
at random, so names need not be unique. Matching ignores case.

Friends see each other's focus time (focus.py's stats): today, this week, all
time, the mascot's level, and whether a block is running right now. A pending
request shows only who is asking, never their stats.
"""

from __future__ import annotations

import random
import re
from datetime import datetime

import focus
import shop

HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{2,20}$")
TAG_RE = re.compile(r"^[0-9]{4}$")
# What a student types: "jayce#4821", with spaces or a leading @ forgiven.
NAME_TAG_RE = re.compile(r"^@?\s*([A-Za-z0-9_]{2,20})\s*#\s*([0-9]{4})$")
FALLBACK_HANDLE = "student"


class InvalidHandle(ValueError):
    pass


def check_handle(value) -> str:
    handle = str(value or "").strip()
    if not HANDLE_RE.match(handle):
        raise InvalidHandle("A name must be 2 to 20 letters, numbers or underscores, with no spaces.")
    return handle


def parse_name_tag(value) -> tuple[str, str] | None:
    """("jayce", "4821") from "jayce#4821", or None if it is not one."""
    match = NAME_TAG_RE.match(str(value or "").strip())
    return (match.group(1), match.group(2)) if match else None


def default_handle(full_name: str | None, email: str | None) -> str:
    """A first name-tag for a student who has never set one: their first
    name, else the start of their email, cut to what a handle allows."""
    for source in ((full_name or "").split()[:1], [(email or "").split("@")[0]]):
        cleaned = re.sub(r"[^A-Za-z0-9_]", "", source[0] if source else "")[:20]
        if len(cleaned) >= 2:
            return cleaned
    return FALLBACK_HANDLE


def pick_tag(taken: set[str], keep: str | None = None, rng: random.Random | None = None) -> str | None:
    """`keep` if it is still free, else a random free tag; None if all 10,000
    are taken for this name."""
    if keep and keep not in taken:
        return keep
    free = [f"{n:04d}" for n in range(10000) if f"{n:04d}" not in taken]
    return (rng or random).choice(free) if free else None


def like_exact(handle: str) -> str:
    """An ilike pattern matching exactly `handle`, case ignored: "_" is a
    LIKE wildcard, and handles may contain it."""
    return handle.replace("\\", "\\\\").replace("_", "\\_")


def card(user: dict) -> dict:
    """Who someone is, as anyone who can see them is shown it."""
    return {
        "name": user.get("full_name") or user.get("handle") or "",
        "handle": user.get("handle"),
        "tag": user.get("handle_tag"),
        "mascot": user.get("mascot"),
        "avatar_url": user.get("avatar_url"),
        "gear": shop.clean_gear(user.get("mascot_gear")),
    }


def study(rows: list[dict], now: datetime, tz_offset: int) -> dict:
    """What a friend sees of someone's focus time."""
    stats = focus.stats(rows, now, tz_offset, {})
    return {
        "today_minutes": stats["today_minutes"],
        "week_minutes": stats["week_minutes"],
        "total_minutes": stats["total_minutes"],
        "level": stats["mascot"]["level"],
        "focusing": any(
            row["status"] == "running" and not focus.finished_at(row, now) for row in rows
        ),
    }
