"""Import timetable: a student's NTU STARS classes onto their calendar.

STARS has no API a student's app can call, so the student uploads what STARS
shows them -- a screenshot or PDF of "Check/Print Courses Registered" or of
the timetable grid, or its text pasted in -- and Gemini reads the classes off
it straight onto the calendar. There is no review step: a class read wrong is
an ordinary event, fixed in the event dialog like any other.

  POST /api/calendar/timetable  multipart `file` (+ form tz, add_modules),
                                or JSON {text, tz?, add_modules?}
       -> {created, removed, skipped, modules_added, google}

Each class becomes ONE repeating event (recurrence.py): weekly from the first
teaching week it meets in to the last, with every week in between that it
does not meet in skipped. Recess week is never a teaching week, so it is
skipped the same way, as are the off weeks of a fortnightly lab. The teaching
weeks' dates come from the academic calendar, or before an admin has entered
one, from the "Week 1 starts" saved on the student's workspace.

Imported events are origin='timetable'. Saving again replaces them -- a
changed index or a dropped course must not leave the old classes behind --
and never touches anything else on the calendar. They are ordinary events
otherwise: editable, and written through to Google when the student is
connected (one Google event per class, with its RRULE).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request

import academic_calendar as cal
import gemini
import google_sync
import ingest
import recurrence
import routes.schedule as schedule_routes
import schedule
from auth import require_auth
from routes.upload import _mime_type
from supabase_client import get_supabase_admin

bp = Blueprint("timetable", __name__, url_prefix="/api/calendar/timetable")

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_CHARS = gemini.TIMETABLE_MAX_CHARS
MAX_CLASSES = 60

DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
# STARS class types -> the calendar's event types (routes/calendar.py).
EVENT_TYPE = {"LEC": "Lecture", "LEC/STUDIO": "Lecture", "TUT": "Tutorial", "SEM": "Tutorial", "LAB": "Lab"}
TYPE_LABEL = {"Lecture": "Lecture", "Tutorial": "Tutorial", "Lab": "Lab"}

_CODE = re.compile(r"^[A-Z]{2,4}\d{3,4}[A-Z]?$")
_TIME = re.compile(r"^(\d{1,2}):?(\d{2})$")


class _Invalid(Exception):
    """Something the student can fix; returned verbatim as 400."""


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


def _clock(value) -> time | None:
    match = _TIME.match(str(value or "").strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    return time(hour, minute) if hour < 24 and minute < 60 else None


def clean_class(raw: dict) -> dict:
    """One class as the student confirmed it (or as Gemini read it) -> the
    checked form. Raises _Invalid naming what is wrong."""
    if not isinstance(raw, dict):
        raise _Invalid("Each class must be an object")
    code = re.sub(r"\s+", "", str(raw.get("course_code") or "")).upper()
    if not _CODE.match(code):
        raise _Invalid(f"'{code or '(blank)'}' is not a course code like SC2001")
    day = str(raw.get("day") or "").strip().upper()[:3]
    if day not in DAYS:
        raise _Invalid(f"{code}: the day must be one of {', '.join(DAYS)}")
    start, end = _clock(raw.get("start_time")), _clock(raw.get("end_time"))
    if start is None or end is None:
        raise _Invalid(f"{code}: times must be HH:MM")
    if end <= start:
        raise _Invalid(f"{code}: the class has to end after it starts")
    weeks = raw.get("weeks") or []
    if not isinstance(weeks, list) or not all(isinstance(w, int) and not isinstance(w, bool) for w in weeks):
        raise _Invalid(f"{code}: weeks must be a list of teaching week numbers")
    # No weeks on the timetable means every one of them.
    weeks = sorted({w for w in weeks if 1 <= w <= schedule.TEACHING_WEEKS}) or list(range(1, schedule.TEACHING_WEEKS + 1))
    class_type = str(raw.get("class_type") or "").strip().upper()[:12] or "LEC"
    return {
        "course_code": code,
        "course_title": str(raw.get("course_title") or "").strip()[:120],
        "class_type": class_type,
        "group": str(raw.get("group") or "").strip()[:20],
        "day": day,
        "start_time": start.strftime("%H:%M"),
        "end_time": end.strftime("%H:%M"),
        "venue": str(raw.get("venue") or "").strip()[:100],
        "weeks": weeks,
    }


def teaching_week_mondays(user_id: str, today: date) -> dict[int, date]:
    """{teaching week: its Monday} for the semester the student is in (or
    about to start); {} when neither the academic calendar nor the student's
    "Week 1 starts" says when that is."""
    semester = cal.pick_semester(schedule_routes._academic_semesters(), today)
    if semester:
        mondays = {
            w["teaching_week"]: schedule.monday_of(w["start_date"])
            for w in semester["weeks"]
            if w.get("week_type") == "teaching" and w.get("teaching_week") and w.get("start_date")
        }
        if mondays:
            return mondays
    _, workspaces = schedule_routes._modules(user_id)
    starts = sorted(d for d in (cal.parse_date(w.get("start_date")) for w in workspaces.values()) if d)
    if not starts:
        return {}
    week_one = schedule.monday_of(starts[-1])
    return {
        n: week_one + timedelta(weeks=n - 1 + (1 if n > schedule.RECESS_AFTER_WEEK else 0))
        for n in range(1, schedule.TEACHING_WEEKS + 1)
    }


def class_event(item: dict, mondays: dict[int, date], tz_name: str, module_id: str | None) -> dict | None:
    """The calendar_events row (without user_id) for one class, or None when
    none of its weeks has a date."""
    weekday = DAYS.index(item["day"])
    dates = sorted(mondays[w] + timedelta(days=weekday) for w in item["weeks"] if w in mondays)
    if not dates:
        return None
    tz = recurrence.zone(tz_name)
    first, last = dates[0], dates[-1]
    meets = set(dates)
    skipped = []
    day = first
    while day < last:
        day += timedelta(weeks=1)
        if day not in meets:
            skipped.append(day.isoformat())
    starts_at = datetime.combine(first, _clock(item["start_time"]), tz)
    ends_at = datetime.combine(first, _clock(item["end_time"]), tz)
    event_type = EVENT_TYPE.get(item["class_type"], "Lecture")
    details = [p for p in (item["course_title"], f"{item['class_type']} {item['group']}".strip()) if p]
    return {
        "title": f"{item['course_code']} {TYPE_LABEL[event_type]}",
        "description": " · ".join(details) or None,
        "location": item["venue"] or None,
        "starts_at": starts_at.astimezone(timezone.utc).isoformat(),
        "ends_at": ends_at.astimezone(timezone.utc).isoformat(),
        "all_day": False,
        "type": event_type,
        "module_id": module_id,
        "origin": "timetable",
        "recurrence": {
            "freq": "weekly",
            "interval": 1,
            "until": last.isoformat(),
            "tz": tz.key,
            "exceptions": skipped,
        },
    }


def _module_ids(user_id: str, codes: set[str], add_missing: bool) -> tuple[dict[str, str], list[str]]:
    """({course code: module id}, the codes a module was created for)."""
    modules, _ = schedule_routes._modules(user_id)
    by_code = {(m.get("module_code") or "").strip().upper(): m["module_id"] for m in modules.values()}
    added = []
    if add_missing:
        for code in sorted(codes - set(by_code)):
            by_code[code] = ingest.resolve_module(user_id, None, code)["module_id"]
            added.append(code)
    return by_code, added


def _truthy(value) -> bool:
    return value is True or str(value).strip().lower() in ("1", "true", "yes", "on")


@bp.post("")
@require_auth
def import_timetable():
    """Read the classes off an upload and put them on the calendar, replacing
    whatever an earlier import added."""
    upload = request.files.get("file")
    if upload is not None and upload.filename:
        options = request.form
        data = upload.read()
        if len(data) > MAX_FILE_BYTES:
            return _error("That file is too large. Try a screenshot of the timetable instead.", 413)
        mime_type, filename = _mime_type(upload.filename, upload.mimetype), upload.filename
    else:
        options = request.get_json(silent=True) or {}
        text = str(options.get("text") or "").strip()
        if not text:
            return _error("Upload a screenshot or PDF of your timetable, or paste its text.", 400)
        data, mime_type, filename = text[:MAX_TEXT_CHARS].encode("utf-8"), "text/plain", "timetable.txt"
    tz_name = str(options.get("tz") or recurrence.DEFAULT_TZ)
    if recurrence.zone(tz_name).key != tz_name:
        tz_name = recurrence.DEFAULT_TZ

    # Before the AI is asked anything: without the weeks' dates there is
    # nowhere to put the classes.
    mondays = teaching_week_mondays(g.user_id, datetime.now(timezone.utc).date())
    if not mondays:
        return _error(
            "The dates of the teaching weeks are not set yet. Set when Week 1 starts on a classroom first.", 422
        )

    try:
        raw = gemini.extract_timetable(data, mime_type, filename)
    except gemini.GeminiNotConfigured:
        return _error("AI is not configured on the server (GEMINI_API_KEY).", 503)
    except gemini.GeminiError as err:
        return _error(str(err), err.status)
    except Exception:
        current_app.logger.exception("Timetable extraction failed for %s", g.user_id)
        return _error("The AI could not read this timetable. Please try again.", 502)

    classes, skipped = [], []
    for item in raw[:MAX_CLASSES]:
        try:
            classes.append(clean_class(item))
        except _Invalid as invalid:
            skipped.append(str(invalid))
    if not classes:
        return _error("No classes could be read from that. Try a clearer screenshot of the STARS timetable.", 422)

    supabase = get_supabase_admin()
    try:
        module_ids, modules_added = _module_ids(
            g.user_id, {c["course_code"] for c in classes}, _truthy(options.get("add_modules"))
        )
        rows = [
            row
            for item in classes
            if (row := class_event(item, mondays, tz_name, module_ids.get(item["course_code"])))
        ]
        if not rows:
            return _error("None of these classes falls in a teaching week with a date.", 422)
        old = (
            supabase.table("calendar_events")
            .select("event_id, google_event_id")
            .eq("user_id", g.user_id)
            .eq("origin", "timetable")
            .execute()
            .data
        )
        if old:
            supabase.table("calendar_events").delete().eq("user_id", g.user_id).eq("origin", "timetable").execute()
        saved = supabase.table("calendar_events").insert([{"user_id": g.user_id, **r} for r in rows]).execute().data
    except Exception:
        current_app.logger.exception("Timetable save failed for %s", g.user_id)
        return _error("Unable to save your timetable. Please try again.", 502)

    # Google last: the calendar here is already right, and a Google failure
    # is reported, not raised (google_sync).
    google = {"synced": 0, "failed": 0}
    for event in old:
        google_sync.push_delete(g.user_id, event.get("google_event_id"))
    for event in saved:
        result = google_sync.push_create(g.user_id, event)
        if result.get("synced"):
            google["synced"] += 1
        elif result.get("connected"):
            google["failed"] += 1
    return _no_store(
        {
            "created": len(saved),
            "removed": len(old),
            # Rows the AI read but that were not a usable class, e.g. no time.
            "skipped": skipped,
            "modules_added": modules_added,
            "google": google,
        }
    ), 201
