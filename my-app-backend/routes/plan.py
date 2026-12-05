"""Course plan routes: the weekly plan and assessment schedule.

The whiteboard's "Table 2". A course outline says what each teaching week
covers and when the assessments fall; AI reads it once and the student
corrects it, which is the charter's "editable checklist for student
confirmation".

    course_outline upload -> extract_course_plan -> module_weeks
                                                 -> assessments
                                                 -> learning_outcomes (pending)

Nothing here is treated as fact until the student says so. Every row carries
`confirmed`, false when AI wrote it, and an extraction never overwrites a row
the student has already confirmed. That is also why the prompt is told to
leave due_date null unless the outline states a real date: a blank the student
fills beats a wrong date they never notice.

  GET  /api/classrooms/<id>/plan          -> {weeks, assessments}
  POST /api/classrooms/<id>/plan/extract  -> read the outline and fill them in
  PUT  /api/classrooms/<id>/plan          -> the student's edits and confirmations
  PATCH /api/classrooms/<id>/plan/weeks/<n>         -> edit or confirm one week
  PATCH /api/classrooms/<id>/plan/assessments/<id>  -> edit, date or confirm one assessment

The outline is also read automatically when it is uploaded (routes/upload.py
-> course_plan.py); extract is for re-reading it.

Schema: migrations/20260923000000_course_plan.sql.
"""

from __future__ import annotations

import re
from uuid import UUID

from flask import Blueprint, current_app, g, jsonify, request

import course_plan
import gemini
import ingest
import routes.schedule as schedule_routes
from auth import require_auth
from supabase_client import get_supabase_admin

bp = Blueprint("plan", __name__)

WEEK_COLUMNS = (
    "module_id, teaching_week, lecture_topic, tutorial_topic, "
    "lecture_content_id, tutorial_content_id, source_content_id, confirmed, updated_at"
)
ASSESSMENT_COLUMNS = (
    "assessment_id, module_id, name, kind, teaching_week, due_date, "
    "weight_percent, format, content_id, source_content_id, confirmed, updated_at"
)
MAX_FORMAT = 300

TEACHING_WEEKS = 13
MAX_NAME = 200
MAX_TOPIC = 500
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Enough of the outline to read a plan from without paying for the whole file.
PLAN_SOURCE_CHARS = 60_000


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


def _week(row: dict) -> dict:
    return {
        "teaching_week": row["teaching_week"],
        "lecture_topic": row.get("lecture_topic") or "",
        "tutorial_topic": row.get("tutorial_topic") or "",
        "lecture_content_id": row.get("lecture_content_id"),
        "tutorial_content_id": row.get("tutorial_content_id"),
        "confirmed": bool(row.get("confirmed")),
    }


def _assessment(row: dict) -> dict:
    return {
        "assessment_id": row["assessment_id"],
        "name": row["name"],
        "kind": row["kind"],
        "teaching_week": row.get("teaching_week"),
        "due_date": row.get("due_date"),
        "weight_percent": float(row["weight_percent"]) if row.get("weight_percent") is not None else None,
        "format": row.get("format") or "",
        "content_id": row.get("content_id"),
        "confirmed": bool(row.get("confirmed")),
    }


def _load_plan(module_id: str) -> dict:
    supabase = get_supabase_admin()
    weeks = (
        supabase.table("module_weeks")
        .select(WEEK_COLUMNS)
        .eq("module_id", module_id)
        .order("teaching_week")
        .execute()
        .data
    )
    assessments = (
        supabase.table("assessments")
        .select(ASSESSMENT_COLUMNS)
        .eq("module_id", module_id)
        .order("teaching_week")
        .order("name")
        .execute()
        .data
    )
    return {
        "weeks": [_week(w) for w in weeks],
        "assessments": [_assessment(a) for a in assessments],
    }


def _outline_text(module_id: str, content_id: str | None) -> tuple[str, str | None]:
    """The course outline to read, as (text, content_id).

    Defaults to the module's most recent course_outline upload, which is what
    the student just dropped in.
    """
    query = (
        get_supabase_admin()
        .table("module_contents")
        .select("content_id, body, created_at")
        .eq("module_id", module_id)
        .eq("content_type", "course_outline")
    )
    if content_id:
        query = query.eq("content_id", content_id)
    rows = query.order("created_at", desc=True).limit(1).execute().data
    if not rows:
        return "", None
    return (rows[0].get("body") or "")[:PLAN_SOURCE_CHARS], rows[0]["content_id"]


@bp.get("/api/classrooms/<module_id>/plan")
@require_auth
def get_plan(module_id: str):
    """Bearer token -> {weeks, assessments} for one classroom."""
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        plan = _load_plan(module_id)
    except Exception:
        current_app.logger.exception("Could not load the plan for %s", module_id)
        return _error("Unable to load the course plan. Please try again.", 502)
    return _no_store(plan)


@bp.post("/api/classrooms/<module_id>/plan/extract")
@require_auth
def extract_plan(module_id: str):
    """{content_id?} -> {weeks, assessments, outcomes_added}.

    Reads the module's course outline and fills in the plan. Rows the student
    has already confirmed are left exactly as they are, so re-running this
    after a corrected upload never undoes their work.
    """
    body = request.get_json(silent=True) or {}
    content_id = str(body.get("content_id") or "").strip() or None
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        text, source_id = _outline_text(module_id, content_id)
    except Exception:
        current_app.logger.exception("Could not read the outline for %s", module_id)
        return _error("Unable to read your course outline. Please try again.", 502)
    if not text.strip():
        return _error("Upload this module's course outline first.", 400)

    try:
        plan = gemini.extract_course_plan(text)
    except gemini.GeminiNotConfigured:
        return _error("AI is not configured on the server (GEMINI_API_KEY).", 503)
    except gemini.GeminiError as err:
        return _error(str(err), err.status)
    except Exception:
        current_app.logger.exception("Course plan extraction failed for %s", module_id)
        return _error("The AI could not read your course outline. Please try again.", 502)

    try:
        saved = course_plan.save_plan(module_id, source_id, plan)
        result = _load_plan(module_id)
    except Exception:
        current_app.logger.exception("Could not save the plan for %s", module_id)
        return _error("Unable to save the course plan. Please try again.", 502)
    result["outcomes_added"] = saved["outcomes_added"]
    result["module_code"] = saved["module_code"]
    result["calendar"] = schedule_routes.sync_milestones(g.user_id, [module_id], schedule_routes.tz_offset_arg(None))
    return _no_store(result)


@bp.put("/api/classrooms/<module_id>/plan")
@require_auth
def update_plan(module_id: str):
    """{weeks?: [...], assessments?: [...]} -> {weeks, assessments}.

    The student's corrections. Anything they send is theirs, so it is stored
    with confirmed=true and a later extraction will leave it alone. An
    assessment with no assessment_id is one they added; `delete: true` removes
    one they do not want.
    """
    body = request.get_json(silent=True) or {}
    weeks = body.get("weeks")
    assessments = body.get("assessments")
    if weeks is None and assessments is None:
        return _error("Send weeks, assessments, or both.", 400)
    if weeks is not None and not isinstance(weeks, list):
        return _error("weeks must be a list.", 400)
    if assessments is not None and not isinstance(assessments, list):
        return _error("assessments must be a list.", 400)

    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        supabase = get_supabase_admin()

        week_rows = []
        for week in weeks or []:
            if not isinstance(week, dict):
                continue
            number = week.get("teaching_week")
            if not isinstance(number, int) or not 1 <= number <= TEACHING_WEEKS:
                return _error(f"teaching_week must be between 1 and {TEACHING_WEEKS}.", 400)
            week_rows.append(
                {
                    "module_id": module_id,
                    "teaching_week": number,
                    "lecture_topic": str(week.get("lecture_topic") or "").strip()[:MAX_TOPIC] or None,
                    "tutorial_topic": str(week.get("tutorial_topic") or "").strip()[:MAX_TOPIC] or None,
                    "confirmed": True,
                }
            )
        if week_rows:
            supabase.table("module_weeks").upsert(week_rows, on_conflict="module_id,teaching_week").execute()

        for item in assessments or []:
            if not isinstance(item, dict):
                continue
            assessment_id = str(item.get("assessment_id") or "").strip() or None
            if item.get("delete") and assessment_id:
                schedule_routes.remove_assessment_events(g.user_id, [assessment_id])
                supabase.table("assessments").delete().eq("assessment_id", assessment_id).eq(
                    "module_id", module_id
                ).execute()
                continue
            name = str(item.get("name") or "").strip()[:MAX_NAME]
            if not name:
                continue
            kind = str(item.get("kind") or "other").strip().lower()
            if kind not in gemini.ASSESSMENT_KINDS:
                kind = "other"
            week = item.get("teaching_week")
            week = week if isinstance(week, int) and 1 <= week <= TEACHING_WEEKS else None
            due = str(item.get("due_date") or "").strip() or None
            if due and not ISO_DATE.match(due):
                return _error("due_date must be a date like 2026-10-13.", 400)
            weight = course_plan.valid_weight(item.get("weight_percent"))
            row = {
                "module_id": module_id,
                "name": name,
                "kind": kind,
                "teaching_week": week,
                "due_date": due,
                "weight_percent": weight,
                "format": str(item.get("format") or "").strip()[:MAX_FORMAT] or None,
                "confirmed": True,
            }
            if assessment_id:
                supabase.table("assessments").update(row).eq("assessment_id", assessment_id).eq(
                    "module_id", module_id
                ).execute()
            else:
                supabase.table("assessments").insert(row).execute()

        plan = _load_plan(module_id)
    except Exception:
        current_app.logger.exception("Could not update the plan for %s", module_id)
        return _error("Unable to save your changes. Please try again.", 502)
    # A dated assessment belongs on the calendar; a changed date moves it.
    plan["calendar"] = schedule_routes.sync_milestones(g.user_id, [module_id], schedule_routes.tz_offset_arg(None))
    return _no_store(plan)


# -- the confirm screen: one row at a time ---------------------------------
#
# Only the fields sent are changed. An edit counts as the student checking the
# row, so it is stored confirmed unless the body says `confirmed: false`;
# otherwise a later re-extraction would overwrite what they typed.


def _topic(value) -> str | None:
    return str(value or "").strip()[:MAX_TOPIC] or None


@bp.patch("/api/classrooms/<module_id>/plan/weeks/<int:teaching_week>")
@require_auth
def patch_week(module_id: str, teaching_week: int):
    """{lecture_topic?, tutorial_topic?, confirmed?} -> {week}."""
    if course_plan.valid_week(teaching_week) is None:
        return _error(f"teaching_week must be between 1 and {TEACHING_WEEKS}.", 400)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error("Send a JSON object.", 400)
    row: dict = {}
    for field in ("lecture_topic", "tutorial_topic"):
        if field in body:
            row[field] = _topic(body[field])
    if "confirmed" in body:
        if not isinstance(body["confirmed"], bool):
            return _error("confirmed must be true or false.", 400)
        row["confirmed"] = body["confirmed"]
    elif row:
        row["confirmed"] = True
    if not row:
        return _error("Send lecture_topic, tutorial_topic or confirmed.", 400)

    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        # Upsert with only the fields sent: the other columns keep their values,
        # and a week the outline left out can still be filled in by hand.
        saved = (
            get_supabase_admin()
            .table("module_weeks")
            .upsert({"module_id": module_id, "teaching_week": teaching_week, **row}, on_conflict="module_id,teaching_week")
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Could not update week %s of %s", teaching_week, module_id)
        return _error("Unable to save your changes. Please try again.", 502)
    return _no_store({"week": _week(saved[0])})


@bp.patch("/api/classrooms/<module_id>/plan/assessments/<assessment_id>")
@require_auth
def patch_assessment(module_id: str, assessment_id: str):
    """{name?, kind?, teaching_week?, due_date?, weight_percent?, confirmed?} -> {assessment}.

    due_date, teaching_week and weight_percent may be null to clear them.
    """
    try:
        UUID(assessment_id)
    except ValueError:
        return _error("No such assessment.", 404)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error("Send a JSON object.", 400)

    # Values the student typed are rejected when wrong rather than dropped,
    # so they see why their change did not stick.
    row: dict = {}
    if "name" in body:
        name = str(body["name"] or "").strip()[:MAX_NAME]
        if not name:
            return _error("name cannot be empty.", 400)
        row["name"] = name
    if "kind" in body:
        kind = str(body["kind"] or "").strip().lower()
        if kind not in gemini.ASSESSMENT_KINDS:
            return _error("kind must be one of: " + ", ".join(sorted(gemini.ASSESSMENT_KINDS)), 400)
        row["kind"] = kind
    if "teaching_week" in body:
        week = body["teaching_week"]
        if week is not None and course_plan.valid_week(week) is None:
            return _error(f"teaching_week must be between 1 and {TEACHING_WEEKS}, or null.", 400)
        row["teaching_week"] = week
    if "due_date" in body:
        due = str(body["due_date"] or "").strip() or None
        if due and not ISO_DATE.match(due):
            return _error("due_date must be a date like 2026-10-13, or null.", 400)
        row["due_date"] = due
    if "weight_percent" in body:
        weight = body["weight_percent"]
        valid = course_plan.valid_weight(weight)
        if weight is not None and valid is None:
            return _error("weight_percent must be between 0 and 100, or null.", 400)
        row["weight_percent"] = valid
    if "format" in body:
        row["format"] = str(body["format"] or "").strip()[:MAX_FORMAT] or None
    if "confirmed" in body:
        if not isinstance(body["confirmed"], bool):
            return _error("confirmed must be true or false.", 400)
        row["confirmed"] = body["confirmed"]
    elif row:
        row["confirmed"] = True
    if not row:
        return _error("Send at least one field to change.", 400)

    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        saved = (
            get_supabase_admin()
            .table("assessments")
            .update(row)
            .eq("assessment_id", assessment_id)
            .eq("module_id", module_id)
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Could not update assessment %s", assessment_id)
        return _error("Unable to save your changes. Please try again.", 502)
    if not saved:
        return _error("No such assessment.", 404)
    calendar = schedule_routes.sync_milestones(g.user_id, [module_id], schedule_routes.tz_offset_arg(None))
    return _no_store({"assessment": _assessment(saved[0]), "calendar": calendar})
