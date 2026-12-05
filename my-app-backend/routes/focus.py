"""Focus timer routes: the top bar's blocks, kept by the server.

  GET  /api/focus                     -> {session, stats}
  POST /api/focus/start               {minutes, module_id?} -> {session, stats}
  POST /api/focus/<id>/pause          -> {session, stats}
  POST /api/focus/<id>/resume         -> {session, stats}
  POST /api/focus/<id>/finish         -> {session, stats}  (only once it has run its length)
  POST /api/focus/<id>/give-up        -> {session, stats}

All take ?tz_offset_minutes= (minutes to ADD to UTC, -getTimezoneOffset()) so
"today" in the stats is the student's day.

`session` is the student's running or paused block, or null. A block that
ran its full length while nobody was looking (the tab was shut) is finished
here the next time anything is asked, so the XP is never lost. The timing
and the arithmetic are focus.py's.

Like every route here the user comes only from the verified Bearer token and
every query is scoped to it.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, g, jsonify, request

import focus
import shop
from auth import require_auth
from routes.calendar import _Invalid, _owned_module_id
from routes.schedule import tz_offset_arg
from supabase_client import get_supabase_admin

bp = Blueprint("focus", __name__, url_prefix="/api/focus")

COLUMNS = "session_id, module_id, planned_minutes, status, started_at, resumed_at, focused_seconds, ended_at"
MIN_MINUTES, MAX_MINUTES = 1, 180


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _table():
    return get_supabase_admin().table("focus_sessions")


def _update(session_id: str, changes: dict) -> dict | None:
    rows = (
        _table()
        .update({**changes, "updated_at": _now().isoformat()})
        .eq("session_id", session_id)
        .eq("user_id", g.user_id)
        .execute()
        .data
    )
    return rows[0] if rows else None


def _live() -> dict | None:
    """The student's running or paused block, finishing it first if it has
    already run its length."""
    rows = _table().select(COLUMNS).eq("user_id", g.user_id).in_("status", list(focus.LIVE)).execute().data
    if not rows:
        return None
    row = rows[0]
    done = focus.finished_at(row, _now())
    if done:
        _update(
            row["session_id"],
            {
                "status": "completed",
                "focused_seconds": focus.planned_seconds(row),
                "resumed_at": None,
                "ended_at": done.isoformat(),
            },
        )
        return None
    return row


def _module_codes() -> dict[str, str]:
    supabase = get_supabase_admin()
    workspaces = supabase.table("workspaces").select("workspace_id").eq("user_id", g.user_id).execute().data
    if not workspaces:
        return {}
    modules = (
        supabase.table("modules")
        .select("module_id, module_code")
        .in_("workspace_id", [w["workspace_id"] for w in workspaces])
        .execute()
        .data
    )
    return {m["module_id"]: m["module_code"] for m in modules}


def purchases() -> list[dict]:
    """The student's shop purchases (shop.py)."""
    return get_supabase_admin().table("shop_purchases").select("item_id, price").eq("user_id", g.user_id).execute().data


def gear(owned: set[str]) -> dict:
    """What the student's mascot is wearing, of what they own."""
    rows = get_supabase_admin().table("users").select("*").eq("user_id", g.user_id).execute().data
    return shop.clean_gear(rows[0].get("mascot_gear") if rows else None, owned)


def stats_now() -> dict:
    """The student's focus stats, with their coins and the mascot's gear."""
    now = _now()
    rows = _table().select(COLUMNS).eq("user_id", g.user_id).execute().data
    bought = purchases()
    out = focus.stats(rows, now, tz_offset_arg(0), _module_codes(), sum(int(p["price"]) for p in bought))
    out["mascot"]["gear"] = gear({p["item_id"] for p in bought})
    return out


def _answer(live: dict | None, status: int = 200):
    now = _now()
    response = jsonify({"session": focus.public(live, now) if live else None, "stats": stats_now()})
    response.headers["Cache-Control"] = "no-store"
    return response, status


def _owned_live(session_id: str) -> dict | None:
    live = _live()
    return live if live and live["session_id"] == session_id else None


@bp.get("")
@require_auth
def current():
    try:
        return _answer(_live())
    except Exception:
        current_app.logger.exception("Could not load focus for %s", g.user_id)
        return _error("Unable to load your focus time.", 502)


@bp.post("/start")
@require_auth
def start():
    body = request.get_json(silent=True) or {}
    minutes = body.get("minutes")
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not MIN_MINUTES <= minutes <= MAX_MINUTES:
        return _error(f"'minutes' must be a whole number from {MIN_MINUTES} to {MAX_MINUTES}", 400)
    try:
        module_id = _owned_module_id(body.get("module_id")) if body.get("module_id") else None
    except _Invalid as invalid:
        return _error(str(invalid), 400)
    try:
        live = _live()
        if live:
            # One block at a time, e.g. a second tab: carry on with that one.
            return _answer(live, 409)
        now = _now().isoformat()
        row = (
            _table()
            .insert(
                {
                    "user_id": g.user_id,
                    "module_id": module_id,
                    "planned_minutes": minutes,
                    "status": "running",
                    "started_at": now,
                    "resumed_at": now,
                }
            )
            .execute()
            .data[0]
        )
        return _answer(row, 201)
    except Exception:
        current_app.logger.exception("Could not start focus for %s", g.user_id)
        return _error("Unable to start the timer. Please try again.", 502)


def _act(session_id: str, action):
    try:
        live = _owned_live(session_id)
        if live is None:
            # Already over: it ran out while nobody was looking (and _live
            # has just finished it), or it was ended in another tab. That is
            # an answer, not an error -- here is how things stand now.
            known = _table().select("session_id").eq("session_id", session_id).eq("user_id", g.user_id).execute().data
            return _answer(None, 200 if known else 404)
        result = action(live)
        if isinstance(result, tuple):  # an error response
            return result
        return _answer(result)
    except Exception:
        current_app.logger.exception("Focus update failed for %s", g.user_id)
        return _error("Unable to update the timer. Please try again.", 502)


def _bank(row: dict) -> int:
    return focus.focused_seconds(row, _now())


@bp.post("/<session_id>/pause")
@require_auth
def pause(session_id: str):
    def action(row):
        if row["status"] != "running":
            return row
        return _update(session_id, {"status": "paused", "focused_seconds": _bank(row), "resumed_at": None})

    return _act(session_id, action)


@bp.post("/<session_id>/resume")
@require_auth
def resume(session_id: str):
    def action(row):
        if row["status"] != "paused":
            return row
        return _update(session_id, {"status": "running", "resumed_at": _now().isoformat()})

    return _act(session_id, action)


@bp.post("/<session_id>/finish")
@require_auth
def finish(session_id: str):
    def action(row):
        if focus.remaining_seconds(row, _now()) > focus.FINISH_GRACE_SECONDS:
            return _error("This block is not finished yet.", 409)
        _update(
            session_id,
            {
                "status": "completed",
                "focused_seconds": focus.planned_seconds(row),
                "resumed_at": None,
                "ended_at": _now().isoformat(),
            },
        )
        return None

    return _act(session_id, action)


@bp.post("/<session_id>/give-up")
@require_auth
def give_up(session_id: str):
    def action(row):
        seconds = _bank(row)
        if seconds < focus.MIN_ABANDON_SECONDS:
            # A misclick: no study time, and the mascot is not put to sleep.
            _table().delete().eq("session_id", session_id).eq("user_id", g.user_id).execute()
            return None
        _update(
            session_id,
            {"status": "abandoned", "focused_seconds": seconds, "resumed_at": None, "ended_at": _now().isoformat()},
        )
        return None

    return _act(session_id, action)
