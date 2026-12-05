"""Dashboard route: everything the home screen needs in one request.

  GET   /api/dashboard                  -> profile, workspaces and their modules
  PATCH /api/workspaces/<workspace_id>  -> set when the semester's week 1 starts

The frontend calls the first once when the signed-in user lands on the dashboard.
Supabase is queried with the secret key (Auth0 means Supabase cannot identify
the caller), so this route is what keeps users to their own data: the user id
comes only from the verified token, never from the request, and every query is
scoped to it.
"""

from __future__ import annotations

from datetime import date, timedelta

from flask import Blueprint, current_app, g, jsonify, request

import routes.schedule as schedule_routes

from auth import _profile_row, require_auth
from supabase_client import get_supabase_admin

bp = Blueprint("dashboard", __name__)

# Explicit columns rather than "*", so a column added to these tables later is
# not sent to the browser without someone deciding it should be.
WORKSPACE_COLUMNS = "workspace_id, name, semester, start_date, created_at"
MODULE_COLUMNS = "module_id, workspace_id, module_code, name, color, icon, last_accessed_at, created_at"


@bp.get("/api/dashboard")
@require_auth
def dashboard():
    """Bearer token -> the user's profile row and workspaces with their modules."""
    profile = _profile_row(g.user)

    try:
        supabase = get_supabase_admin()
        workspaces = (
            supabase.table("workspaces")
            .select(WORKSPACE_COLUMNS)
            .eq("user_id", g.user_id)
            .order("created_at")
            .execute()
            .data
        )
        # Only ids that came back from the user-scoped query above, so another
        # user's modules can never be selected. One query for all workspaces.
        workspace_ids = [w["workspace_id"] for w in workspaces]
        modules = (
            supabase.table("modules")
            .select(MODULE_COLUMNS)
            .in_("workspace_id", workspace_ids)
            .order("module_code")
            .execute()
            .data
            if workspace_ids
            else []
        )
    except Exception:
        current_app.logger.exception("Dashboard query failed for %s", g.user_id)
        return jsonify({"error": "Unable to load your dashboard. Please try again."}), 502

    for workspace in workspaces:
        workspace["modules"] = [m for m in modules if m["workspace_id"] == workspace["workspace_id"]]

    response = jsonify({"profile": profile, "workspaces": workspaces})
    # Per-user data: never let a browser or proxy cache serve it to someone else.
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.patch("/api/workspaces/<workspace_id>")
@require_auth
def update_workspace(workspace_id: str):
    """{start_date: "YYYY-MM-DD" | null} -> {workspace, calendar}.

    The Monday of teaching week 1. Everything that speaks in weeks hangs off
    it: which week it is now, which weeks are behind, and the date of an
    assessment the outline only gave a week for. Any day of that week is
    accepted and stored as its Monday.
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or "start_date" not in body:
        return jsonify({"error": "Send start_date, as a date like 2026-08-10 or null."}), 400
    start = body["start_date"]
    if start is not None:
        try:
            day = date.fromisoformat(str(start))
        except ValueError:
            return jsonify({"error": "start_date must be a date like 2026-08-10, or null."}), 400
        start = (day - timedelta(days=day.weekday())).isoformat()
    try:
        rows = (
            get_supabase_admin()
            .table("workspaces")
            .update({"start_date": start})
            .eq("workspace_id", workspace_id)
            .eq("user_id", g.user_id)
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Could not update workspace %s", workspace_id)
        return jsonify({"error": "Unable to save the semester start. Please try again."}), 502
    if not rows:
        return jsonify({"error": "That workspace does not exist."}), 404
    # Assessments dated by their week have just moved with it.
    calendar = schedule_routes.sync_milestones(g.user_id, tz_offset=schedule_routes.tz_offset_arg(None))
    response = jsonify({"workspace": {k: rows[0].get(k) for k in WORKSPACE_COLUMNS.replace(" ", "").split(",")}, "calendar": calendar})
    response.headers["Cache-Control"] = "no-store"
    return response
