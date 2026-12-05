"""Friends routes: name#tags, friend requests, and friends' focus time.

  GET    /api/friends                     -> the Friends page (below)
  PATCH  /api/friends/me                  {handle} -> change the name part of your name#tag
  POST   /api/friends/requests            {name_tag: "jayce#4821"} -> send a request
  POST   /api/friends/<friendship_id>/accept
  DELETE /api/friends/<friendship_id>     decline, cancel or unfriend

Every route answers with the whole page, so the client never patches its own
copy:

  {me:       {name, handle, tag, mascot, avatar_url, today_minutes, week_minutes, total_minutes, level, focusing},
   friends:  [{friendship_id, since, ...the same}],
   incoming: [{friendship_id, sent_at, name, handle, tag, mascot, avatar_url}],
   outgoing: [{friendship_id, sent_at, ...the same}]}

All take ?tz_offset_minutes= so "today" is the viewer's day, for everyone on
the list. A student is given a name#tag the first time they open any of
this (friends.default_handle), so nobody has to set one up first.

Like every route here the user comes only from the verified Bearer token; a
friendship is acted on only by the two students in it.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, g, jsonify, request

import friends
from auth import require_auth
from routes.focus import COLUMNS as FOCUS_COLUMNS
from routes.schedule import tz_offset_arg
from supabase_client import get_supabase_admin

bp = Blueprint("friends", __name__, url_prefix="/api/friends")

# The whole row, not a column list: avatar_url and mascot come from later
# migrations a database may not have, and friends.card reads them with .get.
USER_COLUMNS = "*"
FRIENDSHIP_COLUMNS = "friendship_id, requester_id, addressee_id, status, created_at, responded_at"
# Two students can race for the last free tag; try a few times before giving up.
TAG_ATTEMPTS = 5


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _db():
    return get_supabase_admin()


def _me() -> dict | None:
    rows = _db().table("users").select(USER_COLUMNS).eq("user_id", g.user_id).execute().data
    return rows[0] if rows else None


def _taken_tags(handle: str) -> set[str]:
    rows = (
        _db().table("users").select("user_id, handle_tag").ilike("handle", friends.like_exact(handle)).execute().data
    )
    return {r["handle_tag"] for r in rows if r.get("handle_tag") and r["user_id"] != g.user_id}


def _set_handle(handle: str, keep_tag: str | None) -> dict:
    """Save `handle` with `keep_tag` if no one else has that name#tag, else a
    random free tag. Raises InvalidHandle if every tag is taken."""
    for _ in range(TAG_ATTEMPTS):
        tag = friends.pick_tag(_taken_tags(handle), keep=keep_tag)
        if tag is None:
            raise friends.InvalidHandle("That name is very popular. Please pick another.")
        try:
            rows = (
                _db()
                .table("users")
                .update({"handle": handle, "handle_tag": tag})
                .eq("user_id", g.user_id)
                .execute()
                .data
            )
            return rows[0]
        except Exception:
            # Most likely the unique index: someone took that tag just now.
            current_app.logger.warning("Could not save %s#%s for %s, retrying", handle, tag, g.user_id, exc_info=True)
            keep_tag = None
    raise RuntimeError("could not save a name#tag")


def _ensure_me() -> dict | None:
    me = _me()
    if me and not me.get("handle"):
        me = _set_handle(friends.default_handle(me.get("full_name"), me.get("user_email")), None)
    return me


def _friendships() -> list[dict]:
    table = _db().table
    sent = table("friendships").select(FRIENDSHIP_COLUMNS).eq("requester_id", g.user_id).execute().data
    received = table("friendships").select(FRIENDSHIP_COLUMNS).eq("addressee_id", g.user_id).execute().data
    return sent + received


def _other(friendship: dict) -> str:
    return friendship["addressee_id"] if friendship["requester_id"] == g.user_id else friendship["requester_id"]


def _page(me: dict, status: int = 200):
    now, tz = _now(), tz_offset_arg(0)
    links = _friendships()
    others = {_other(f) for f in links}
    found = _db().table("users").select(USER_COLUMNS).in_("user_id", list(others)).execute().data if others else []
    people = {u["user_id"]: u for u in found}
    accepted = [f for f in links if f["status"] == "accepted" and _other(f) in people]
    watched = [g.user_id] + [_other(f) for f in accepted]
    sessions: dict[str, list[dict]] = {uid: [] for uid in watched}
    for row in _db().table("focus_sessions").select(f"user_id, {FOCUS_COLUMNS}").in_("user_id", watched).execute().data:
        sessions.setdefault(row["user_id"], []).append(row)

    def pending(f: dict) -> dict:
        return {"friendship_id": f["friendship_id"], "sent_at": f["created_at"], **friends.card(people[_other(f)])}

    body = {
        "me": {**friends.card(me), **friends.study(sessions[g.user_id], now, tz)},
        "friends": sorted(
            (
                {
                    "friendship_id": f["friendship_id"],
                    "since": f.get("responded_at") or f["created_at"],
                    **friends.card(people[_other(f)]),
                    **friends.study(sessions[_other(f)], now, tz),
                }
                for f in accepted
            ),
            key=lambda p: (p["name"] or "").lower(),
        ),
        "incoming": [
            pending(f) for f in links if f["status"] == "pending" and f["addressee_id"] == g.user_id and _other(f) in people
        ],
        "outgoing": [
            pending(f) for f in links if f["status"] == "pending" and f["requester_id"] == g.user_id and _other(f) in people
        ],
    }
    response = jsonify(body)
    response.headers["Cache-Control"] = "no-store"
    return response, status


def _guarded(work):
    """Run `work(me)` for a student with a profile row, turning failures into answers."""
    try:
        me = _ensure_me()
        if me is None:
            return _error("Your profile is not set up yet. Please sign in again.", 409)
        return work(me)
    except friends.InvalidHandle as invalid:
        return _error(str(invalid), 400)
    except Exception:
        current_app.logger.exception("Friends request failed for %s", g.user_id)
        return _error("Unable to load your friends. Please try again.", 502)


@bp.get("")
@require_auth
def page():
    return _guarded(_page)


@bp.patch("/me")
@require_auth
def rename():
    body = request.get_json(silent=True) or {}

    def work(me):
        handle = friends.check_handle(body.get("handle"))
        if handle != me.get("handle"):
            me = _set_handle(handle, me.get("handle_tag"))
        return _page(me)

    return _guarded(work)


@bp.post("/requests")
@require_auth
def send():
    body = request.get_json(silent=True) or {}

    def work(me):
        parsed = friends.parse_name_tag(body.get("name_tag"))
        if not parsed:
            return _error("Type their name#tag, like jayce#4821.", 400)
        handle, tag = parsed
        found = (
            _db()
            .table("users")
            .select("user_id")
            .ilike("handle", friends.like_exact(handle))
            .eq("handle_tag", tag)
            .execute()
            .data
        )
        if not found:
            return _error(f"No one has the name#tag {handle}#{tag}.", 404)
        them = found[0]["user_id"]
        if them == g.user_id:
            return _error("That is your own name#tag.", 400)
        existing = next((f for f in _friendships() if _other(f) == them), None)
        if existing and existing["status"] == "accepted":
            return _error("You are already friends.", 409)
        if existing and existing["requester_id"] == g.user_id:
            return _error("You have already sent them a request.", 409)
        if existing:
            # They asked first: asking back is saying yes.
            _accept(existing)
            return _page(me)
        try:
            _db().table("friendships").insert(
                {
                    "requester_id": g.user_id,
                    "addressee_id": them,
                    "status": "pending",
                    "created_at": _now().isoformat(),
                }
            ).execute()
        except Exception:
            # The pair index: their request crossed ours. Show how it stands.
            current_app.logger.warning("Friend request %s -> %s crossed another", g.user_id, them, exc_info=True)
        return _page(me, 201)

    return _guarded(work)


def _accept(friendship: dict) -> None:
    (
        _db()
        .table("friendships")
        .update({"status": "accepted", "responded_at": _now().isoformat()})
        .eq("friendship_id", friendship["friendship_id"])
        .eq("addressee_id", g.user_id)
        .execute()
    )


def _mine(friendship_id: str) -> dict | None:
    return next((f for f in _friendships() if f["friendship_id"] == friendship_id), None)


@bp.post("/<friendship_id>/accept")
@require_auth
def accept(friendship_id: str):
    def work(me):
        friendship = _mine(friendship_id)
        if not friendship or friendship["addressee_id"] != g.user_id:
            return _error("That request is no longer there.", 404)
        if friendship["status"] == "pending":
            _accept(friendship)
        return _page(me)

    return _guarded(work)


@bp.delete("/<friendship_id>")
@require_auth
def remove(friendship_id: str):
    def work(me):
        if not _mine(friendship_id):
            return _error("That friend or request is no longer there.", 404)
        _db().table("friendships").delete().eq("friendship_id", friendship_id).execute()
        return _page(me)

    return _guarded(work)
