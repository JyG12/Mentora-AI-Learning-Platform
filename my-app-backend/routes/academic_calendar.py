"""The NTU academic calendar: which week of the semester a day falls in.

NTU publishes one academic calendar a year, and every student has the same
one, so an admin enters it once and it is stored once (academic_semesters,
academic_weeks, academic_holidays). The calendar page reads it to label its
views: 5-11 Oct 2026 is "Week 8 · AY26/27 S1".

  GET  /api/academic-calendar    -> {semesters: [{..., short, weeks, holidays}], public_holidays, today}
  POST /api/public-holidays/sync admin: refresh Singapore's public holidays from data.gov.sg now
  POST /api/academic-calendar    admin: the calendar -> its semesters, saved
         multipart `file`        the calendar PDF or image, read by Gemini
         JSON {academic_year, semesters: [{name, periods}], holidays?}
                                 the same periods typed in, no AI involved
         dry_run=true            either way: preview the weeks and warnings
                                 without saving

A period is how the calendar states it: {label, week_type (orientation,
teaching, recess, revision, exam), first_teaching_week?, last_teaching_week?,
start_date, end_date}. academic_calendar.expand_periods cuts each into dated
weeks and reports anything that does not add up.

Re-entering a semester replaces its weeks and holidays and keeps its id.

Schema: migrations/20261011000200_academic_calendar.sql.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request

import academic_calendar as cal
import gemini
import public_holidays
from auth import require_admin, require_auth
from routes.upload import _mime_type
from supabase_client import get_supabase_admin

bp = Blueprint("academic_calendar", __name__)

# Week boundaries and "today" are NTU's, whatever timezone the server runs in.
SCHOOL_TZ = timezone(timedelta(hours=8))
MAX_CALENDAR_BYTES = 20 * 1024 * 1024

SEMESTER_COLUMNS = "semester_id, institution, academic_year, name, start_date, end_date"
WEEK_COLUMNS = "semester_id, position, week_type, teaching_week, label, start_date, end_date"


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


def _truthy(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes")


def _with_short(semester: dict) -> dict:
    return {**semester, "short": cal.short_name(semester.get("academic_year", ""), semester.get("name", ""))}


@bp.get("/api/academic-calendar")
@require_auth
def academic_calendar():
    """-> {semesters, public_holidays, today}: every stored semester with its
    weeks, oldest first, and every Singapore public holiday.

    A handful of semesters a year at ~17 weeks each, so the page takes it all
    in one call and looks weeks up locally as the student pages through. The
    public holidays come from data.gov.sg and refresh themselves weekly
    (public_holidays.py); that never holds this up for long or breaks it."""
    public_holidays.ensure_fresh()
    try:
        supabase = get_supabase_admin()
        semesters = supabase.table("academic_semesters").select(SEMESTER_COLUMNS).order("start_date").execute().data
        ids = [s["semester_id"] for s in semesters]
        weeks = holidays = []
        if ids:
            weeks = supabase.table("academic_weeks").select(WEEK_COLUMNS).in_("semester_id", ids).order("position").execute().data
            holidays = (
                supabase.table("academic_holidays")
                .select("semester_id, name, holiday_date")
                .in_("semester_id", ids)
                .order("holiday_date")
                .execute()
                .data
            )
    except Exception:
        current_app.logger.exception("Could not load the academic calendar")
        return _error("Unable to load the academic calendar. Please try again.", 502)
    out = []
    for s in semesters:
        sid = s["semester_id"]
        out.append(
            {
                **_with_short(s),
                "weeks": [{k: w[k] for k in w if k != "semester_id"} for w in weeks if w["semester_id"] == sid],
                "holidays": [{"name": h["name"], "date": h["holiday_date"]} for h in holidays if h["semester_id"] == sid],
            }
        )
    return _no_store(
        {
            "semesters": out,
            "public_holidays": public_holidays.stored(),
            "today": datetime.now(SCHOOL_TZ).date().isoformat(),
        }
    )


@bp.post("/api/public-holidays/sync")
@require_admin
def sync_public_holidays():
    """Admin: refresh the public holidays from data.gov.sg now, rather than
    waiting for the weekly refresh. -> {holidays: count}."""
    try:
        count = public_holidays.sync()
    except Exception:
        current_app.logger.exception("Public holiday sync failed")
        return _error("Could not fetch the public holidays from data.gov.sg. Please try again.", 502)
    return _no_store({"holidays": count})


def _read_upload() -> tuple[dict | None, str, tuple | None]:
    """The calendar as {institution?, academic_year, semesters, holidays}, from
    a file (Gemini) or a JSON body. Returns (raw, source_name, error)."""
    upload_file = request.files.get("file")
    if upload_file is not None and upload_file.filename:
        data = upload_file.read()
        if len(data) > MAX_CALENDAR_BYTES:
            return None, "", _error("That file is too large for an academic calendar.", 413)
        try:
            raw = gemini.extract_academic_calendar(
                data, _mime_type(upload_file.filename, upload_file.mimetype), upload_file.filename
            )
        except gemini.GeminiNotConfigured:
            return None, "", _error("AI is not configured on the server (GEMINI_API_KEY). Send the periods as JSON instead.", 503)
        except gemini.GeminiError as err:
            return None, "", _error(str(err), err.status)
        except Exception:
            current_app.logger.exception("Academic calendar extraction failed for %s", upload_file.filename)
            return None, "", _error("The AI could not read this calendar. Please try again.", 502)
        for field in ("academic_year", "institution"):
            override = (request.form.get(field) or "").strip()
            if override:
                raw[field] = override
        return raw, upload_file.filename[:255], None
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("semesters"), list):
        return None, "", _error("Send the calendar as a 'file', or as JSON with academic_year and semesters.", 400)
    return body, "entered by hand", None


@bp.post("/api/academic-calendar")
@require_admin
def save_academic_calendar():
    """-> {saved, semesters, warnings}. See the module docstring."""
    raw, source, failure = _read_upload()
    if failure:
        return failure
    dry_run = _truthy(request.form.get("dry_run")) or _truthy((request.get_json(silent=True) or {}).get("dry_run"))

    semesters, warnings = cal.clean_calendar(raw)
    if not semesters:
        return _error("No semester weeks could be read. " + " ".join(warnings), 422)
    preview = [_with_short(cal.to_json(s)) for s in semesters]
    if dry_run:
        return _no_store({"saved": False, "semesters": preview, "warnings": warnings})
    if not semesters[0]["academic_year"]:
        return _error("The academic year could not be read. Send it as academic_year.", 422)

    try:
        supabase = get_supabase_admin()
        for semester, shown in zip(semesters, preview):
            saved = (
                supabase.table("academic_semesters")
                .upsert(
                    {
                        "institution": semester["institution"],
                        "academic_year": semester["academic_year"],
                        "name": semester["name"],
                        "start_date": semester["start_date"].isoformat(),
                        "end_date": semester["end_date"].isoformat(),
                        "source_filename": source,
                        "uploaded_by": g.user_id,
                    },
                    on_conflict="institution,academic_year,name",
                )
                .execute()
                .data[0]
            )
            sid = saved["semester_id"]
            shown["semester_id"] = sid
            supabase.table("academic_weeks").delete().eq("semester_id", sid).execute()
            supabase.table("academic_weeks").insert(
                [{"semester_id": sid, **cal.to_json(w)} for w in semester["weeks"]]
            ).execute()
            supabase.table("academic_holidays").delete().eq("semester_id", sid).execute()
            if semester["holidays"]:
                supabase.table("academic_holidays").insert(
                    [{"semester_id": sid, "name": h["name"], "holiday_date": h["date"].isoformat()} for h in semester["holidays"]]
                ).execute()
    except Exception:
        current_app.logger.exception("Could not save the academic calendar (%s)", source)
        return _error("The calendar was read but could not be saved. Please try again.", 502)
    return _no_store({"saved": True, "semesters": preview, "warnings": warnings})
