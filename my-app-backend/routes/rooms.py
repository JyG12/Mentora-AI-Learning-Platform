"""Study rooms: friends focusing together, each on their own timer.

  GET  /api/rooms                 -> the Study rooms page (below); also "I am still here"
  POST /api/rooms                 {name?} -> open a room and go into it
  POST /api/rooms/<room_id>/join  -> go into a friend's room
  POST /api/rooms/leave           -> leave the room you are in

Every route answers with the whole page:

  {room: {room_id, name, is_owner, owner: {name, handle, tag, mascot, avatar_url},
          members: [{is_me, joined_at, name, handle, tag, mascot, avatar_url,
                     today_minutes, week_minutes, total_minutes, level, focusing,
                     timer: {status: running|paused|idle, planned_minutes, remaining_seconds, ends_at}}]}
         | null,
   open: [{room_id, name, owner: {...}, members: [{name, mascot, avatar_url, focusing}]}]}

`open` is the rooms the student's friends own (the one they are in left
out). Only the owner's friends can see a room or join it; once in, every
member sees every other member, friends or not, since joining is choosing to
study in company. Timers are each member's own focus_sessions block
(routes/focus.py), so nothing about a timer is stored here.

The page polls GET every few seconds while open, which keeps the student's
last_seen_at fresh. Anyone not seen for STALE_SECONDS (they shut the tab) is
taken out of their room the next time anyone looks.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request

import focus
import friends
from auth import require_auth
from routes.focus import COLUMNS as FOCUS_COLUMNS
from routes.friends import USER_COLUMNS, _friendships, _other
from routes.schedule import tz_offset_arg
from supabase_client import get_supabase_admin

bp = Blueprint("rooms", __name__, url_prefix="/api/rooms")

MAX_MEMBERS = 8
STALE_SECONDS = 120
NAME_MAX = 40


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _table(name: str):
    return get_supabase_admin().table(name)


def _membership(user_id: str) -> dict | None:
    rows = _table("study_room_members").select("*").eq("user_id", user_id).execute().data
    return rows[0] if rows else None


def _leave(user_id: str) -> None:
    """Take `user_id` out of their room; the room closes when it empties,
    and passes to the longest-standing member when its owner goes."""
    member = _membership(user_id)
    if not member:
        return
    room_id = member["room_id"]
    _table("study_room_members").delete().eq("user_id", user_id).execute()
    rest = sorted(
        _table("study_room_members").select("*").eq("room_id", room_id).execute().data,
        key=lambda m: m["joined_at"],
    )
    if not rest:
        _table("study_rooms").delete().eq("room_id", room_id).execute()
        return
    rooms = _table("study_rooms").select("*").eq("room_id", room_id).execute().data
    if rooms and rooms[0]["owner_id"] == user_id:
        _table("study_rooms").update({"owner_id": rest[0]["user_id"]}).eq("room_id", room_id).execute()


def _sweep(now: datetime) -> None:
    """Take out everyone whose page stopped polling."""
    cutoff = (now - timedelta(seconds=STALE_SECONDS)).isoformat()
    for member in _table("study_room_members").select("user_id").lt("last_seen_at", cutoff).execute().data:
        _leave(member["user_id"])


def _friend_ids() -> set[str]:
    return {_other(f) for f in _friendships() if f["status"] == "accepted"}


def _timer(rows: list[dict], now: datetime) -> dict:
    live = next(
        (r for r in rows if r["status"] in focus.LIVE and not focus.finished_at(r, now)),
        None,
    )
    if not live:
        return {"status": "idle", "planned_minutes": None, "remaining_seconds": None, "ends_at": None}
    shown = focus.public(live, now)
    return {
        "status": live["status"],
        "planned_minutes": shown["planned_minutes"],
        "remaining_seconds": shown["remaining_seconds"],
        "ends_at": shown["ends_at"],
    }


def _page(status: int = 200):
    now, tz = _now(), tz_offset_arg(0)
    # "Still here" first, so coming back to a page that slept is not a leave.
    _table("study_room_members").update({"last_seen_at": now.isoformat()}).eq("user_id", g.user_id).execute()
    _sweep(now)
    mine = _membership(g.user_id)

    friend_ids = _friend_ids()
    owners = list(friend_ids | {g.user_id})
    rooms = _table("study_rooms").select("*").in_("owner_id", owners).execute().data
    if mine and not any(r["room_id"] == mine["room_id"] for r in rooms):
        # In a room whose owner is not (or no longer) a friend, e.g. it was
        # handed over when the friend who opened it left.
        rooms += _table("study_rooms").select("*").eq("room_id", mine["room_id"]).execute().data
    room_ids = [r["room_id"] for r in rooms]
    members = _table("study_room_members").select("*").in_("room_id", room_ids).execute().data if room_ids else []
    people_ids = list({m["user_id"] for m in members} | {r["owner_id"] for r in rooms})
    people = (
        {u["user_id"]: u for u in _table("users").select(USER_COLUMNS).in_("user_id", people_ids).execute().data}
        if people_ids
        else {}
    )

    def card(user_id: str) -> dict:
        return friends.card(people.get(user_id, {}))

    def members_of(room_id: str) -> list[dict]:
        return sorted((m for m in members if m["room_id"] == room_id), key=lambda m: m["joined_at"])

    room = None
    if mine:
        current = next(r for r in rooms if r["room_id"] == mine["room_id"])
        inside = members_of(current["room_id"])
        sessions: dict[str, list[dict]] = {m["user_id"]: [] for m in inside}
        for row in (
            _table("focus_sessions").select(f"user_id, {FOCUS_COLUMNS}").in_("user_id", list(sessions)).execute().data
        ):
            sessions.setdefault(row["user_id"], []).append(row)
        room = {
            "room_id": current["room_id"],
            "name": current["name"],
            "is_owner": current["owner_id"] == g.user_id,
            "owner": card(current["owner_id"]),
            "members": [
                {
                    "is_me": m["user_id"] == g.user_id,
                    "joined_at": m["joined_at"],
                    **card(m["user_id"]),
                    **friends.study(sessions[m["user_id"]], now, tz),
                    "timer": _timer(sessions[m["user_id"]], now),
                }
                for m in inside
            ],
        }

    live_sessions = (
        _table("focus_sessions")
        .select("user_id, status, planned_minutes, resumed_at, focused_seconds")
        .in_("user_id", [m["user_id"] for m in members])
        .in_("status", list(focus.LIVE))
        .execute()
        .data
        if members
        else []
    )
    focusing = {s["user_id"] for s in live_sessions if s["status"] == "running" and not focus.finished_at(s, now)}
    open_rooms = [
        {
            "room_id": r["room_id"],
            "name": r["name"],
            "owner": card(r["owner_id"]),
            "members": [
                {
                    "name": card(m["user_id"])["name"],
                    "mascot": card(m["user_id"])["mascot"],
                    "avatar_url": card(m["user_id"])["avatar_url"],
                    "focusing": m["user_id"] in focusing,
                }
                for m in members_of(r["room_id"])
            ],
        }
        for r in rooms
        if r["owner_id"] in friend_ids and (not mine or r["room_id"] != mine["room_id"]) and members_of(r["room_id"])
    ]
    response = jsonify({"room": room, "open": open_rooms})
    response.headers["Cache-Control"] = "no-store"
    return response, status


def _guarded(work):
    try:
        return work()
    except Exception:
        current_app.logger.exception("Study room request failed for %s", g.user_id)
        return _error("Unable to load study rooms. Please try again.", 502)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


def _join(room_id: str) -> None:
    now = _now().isoformat()
    _leave(g.user_id)
    _table("study_room_members").insert(
        {"user_id": g.user_id, "room_id": room_id, "joined_at": now, "last_seen_at": now}
    ).execute()


@bp.get("")
@require_auth
def page():
    return _guarded(_page)


@bp.post("")
@require_auth
def create():
    body = request.get_json(silent=True) or {}

    def work():
        name = " ".join(str(body.get("name") or "").split())[:NAME_MAX]
        if not name:
            me = _table("users").select(USER_COLUMNS).eq("user_id", g.user_id).execute().data
            first = ((me[0].get("full_name") or me[0].get("handle") or "") if me else "").split()
            name = f"{first[0]}'s room"[:NAME_MAX] if first else "Study room"
        room = (
            _table("study_rooms")
            .insert({"owner_id": g.user_id, "name": name, "created_at": _now().isoformat()})
            .execute()
            .data[0]
        )
        _join(room["room_id"])
        return _page(201)

    return _guarded(work)


@bp.post("/<room_id>/join")
@require_auth
def join(room_id: str):
    def work():
        mine = _membership(g.user_id)
        if mine and mine["room_id"] == room_id:
            return _page()
        rooms = _table("study_rooms").select("*").eq("room_id", room_id).execute().data if _is_uuid(room_id) else []
        if not rooms or (rooms[0]["owner_id"] != g.user_id and rooms[0]["owner_id"] not in _friend_ids()):
            return _error("That room is closed, or it is not a friend's.", 404)
        inside = _table("study_room_members").select("user_id").eq("room_id", room_id).execute().data
        if len(inside) >= MAX_MEMBERS:
            return _error(f"That room is full ({MAX_MEMBERS} people).", 409)
        _join(room_id)
        return _page()

    return _guarded(work)


@bp.post("/leave")
@require_auth
def leave():
    def work():
        _leave(g.user_id)
        return _page()

    return _guarded(work)
