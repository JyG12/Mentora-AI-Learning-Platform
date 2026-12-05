"""Study schedule routes: the deadlines list and the revision planner.

  GET  /api/deadlines          -> {deadlines}: every dated assessment and
                                  every calendar event saved as a Quiz, Exam
                                  or Deadline ahead, soonest first
  POST /api/schedule/generate  -> write the next fortnight's revision blocks
                                  (schedule.py) into calendar_events

The planner reads three things the rest of the backend already keeps:
assessments (routes/plan.py), topic_mastery (routes/evaluation.py) and the
calendar (routes/calendar.py, Google events included). It writes ordinary
calendar events, tagged so a later run replaces its own future blocks and
nothing else, and pushes each one to Google when the student is connected.

Like every route here the user comes only from the verified Bearer token and
every query is scoped to that user's workspaces.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request

import academic_calendar as cal
import google_sync
import recurrence
import schedule
from auth import _profile_row, require_auth
from supabase_client import get_supabase_admin

bp = Blueprint("schedule", __name__)

MODULE_COLUMNS = "module_id, workspace_id, module_code, name"
ASSESSMENT_COLUMNS = "assessment_id, module_id, name, kind, teaching_week, due_date, weight_percent, format, confirmed"
EVENT_COLUMNS = (
    "event_id, workspace_id, module_id, title, description, location, "
    "starts_at, ends_at, all_day, type, color_id, source, google_event_id, assessment_id, "
    "recurrence, origin, created_at, updated_at"
)

# How far ahead the deadlines list looks for exam-like calendar events.
DEADLINE_HORIZON_DAYS = 120
MAX_DAYS = 28
MAX_BLOCK_MINUTES = 180


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


def _parse_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _parse_instant(value: str) -> datetime:
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(text)
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def tz_offset_arg(default: int | None = 0) -> int | None:
    """?tz_offset_minutes= : the browser's offset from UTC, in minutes to ADD
    to UTC to get local time (-getTimezoneOffset()). `default` when absent."""
    raw = request.args.get("tz_offset_minutes")
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(-14 * 60, min(14 * 60, value))


def local_day(instant: datetime, tz_offset: int) -> date:
    return (instant.astimezone(timezone.utc) + timedelta(minutes=tz_offset)).date()


def event_day(event: dict, tz_offset: int | None) -> date:
    """The calendar day an event is on, as the student sees it.

    An all-day event is stored at a midnight, but whose midnight varies: UTC
    for the planner's markers, the browser's for one saved in the event
    dialog, the calendar's own zone once Google has echoed it back. Noon of
    the stored day is the same date in all three. A timed event needs the
    browser's offset; without one this is the UTC day.
    """
    start = _parse_instant(event["starts_at"])
    if event.get("all_day"):
        return (start + timedelta(hours=12)).date()
    return local_day(start, tz_offset or 0)


def _on_day(event: dict, day: date, tz_offset: int | None) -> bool:
    """Whether the event already sits on `day`. A timed event read without
    the browser's offset is given a day either side, so a sync that does not
    know the zone never drags an exam off its date."""
    on = event_day(event, tz_offset)
    if event.get("all_day") or tz_offset is not None:
        return on == day
    return abs((on - day).days) <= 1


# -- loading ---------------------------------------------------------------


def _modules(user_id: str) -> tuple[dict, dict]:
    """({module_id: module}, {workspace_id: workspace}) for the caller."""
    supabase = get_supabase_admin()
    workspaces = (
        supabase.table("workspaces").select("workspace_id, start_date").eq("user_id", user_id).execute().data
    )
    by_workspace = {w["workspace_id"]: w for w in workspaces}
    if not by_workspace:
        return {}, {}
    # Week 1 is the school's, from the academic calendar; a date a student
    # saved on the workspace only counts until an admin has entered one.
    week_one = calendar_week_one(_academic_semesters(), datetime.now(timezone.utc).date())
    if week_one:
        by_workspace = {wid: {**w, "start_date": week_one.isoformat()} for wid, w in by_workspace.items()}
    modules = (
        supabase.table("modules").select(MODULE_COLUMNS).in_("workspace_id", list(by_workspace)).execute().data
    )
    return {m["module_id"]: m for m in modules}, by_workspace


def calendar_week_one(semesters: list[dict], today: date) -> date | None:
    """The Monday of teaching week 1 of the semester in session today (else
    the next to start, else the last), from the academic calendar; None
    without one."""
    semester = cal.pick_semester(semesters, today)
    if not semester:
        return None
    week = next(
        (w for w in semester["weeks"] if w.get("week_type") == "teaching" and w.get("teaching_week") == 1), None
    )
    return week["start_date"] if week else None


def _academic_semesters() -> list[dict]:
    """Every semester of the school's academic calendar with its weeks, dates
    parsed; [] until an admin has entered one. Never raises: without it,
    assessments fall back to the Friday of their week."""
    try:
        supabase = get_supabase_admin()
        semesters = supabase.table("academic_semesters").select("semester_id, start_date, end_date").execute().data
        if not semesters:
            return []
        weeks = (
            supabase.table("academic_weeks")
            .select("semester_id, position, week_type, teaching_week, start_date, end_date")
            .in_("semester_id", [s["semester_id"] for s in semesters])
            .execute()
            .data
        )
    except Exception:  # noqa: BLE001
        current_app.logger.exception("Could not load the academic calendar")
        return []
    out = []
    for semester in semesters:
        own = sorted((w for w in weeks if w["semester_id"] == semester["semester_id"]), key=lambda w: w["position"])
        out.append(
            {
                **semester,
                "weeks": [
                    {**w, "start_date": cal.parse_date(w["start_date"]), "end_date": cal.parse_date(w["end_date"])}
                    for w in own
                ],
            }
        )
    return out


def _semester_weeks(semesters: list[dict], week_one: date | None) -> list[dict]:
    """The weeks of the semester a workspace is in: the one its "Week 1
    starts" falls in, else the one in session (or next) today."""
    if week_one:
        for semester in semesters:
            first, last = cal.parse_date(semester["start_date"]), cal.parse_date(semester["end_date"])
            if first and last and first <= week_one <= last:
                return semester["weeks"]
    semester = cal.pick_semester(semesters, datetime.now(timezone.utc).date())
    return semester["weeks"] if semester else []


def _assessments(modules: dict, workspaces: dict) -> list[dict]:
    """The caller's assessments with a date, stated or inferred from the week.

    `due` is the day (`due_end` is kept equal to it). An assessment with only
    a week falls on that week's Monday, taken from the academic calendar
    (academic_calendar.resolve_assessment) or, before one is entered, counted
    from the workspace's "Week 1 starts"; an undated final falls on the Monday
    of the exam period. Either way it is `inferred`, and its marker is titled
    "... (T.B.C)" (schedule.milestone_rows).
    """
    if not modules:
        return []
    rows = (
        get_supabase_admin()
        .table("assessments")
        .select(ASSESSMENT_COLUMNS)
        .in_("module_id", list(modules))
        .execute()
        .data
    )
    semesters = _academic_semesters()
    out = []
    for row in rows:
        module = modules[row["module_id"]]
        start = _parse_date(workspaces.get(module["workspace_id"], {}).get("start_date"))
        due = _parse_date(row.get("due_date"))
        due_end = due
        inferred = False
        if due is None:
            weeks = _semester_weeks(semesters, start)
            if weeks:
                when = cal.resolve_assessment(
                    {"teaching_week": row.get("teaching_week"), "due_date": None, "kind": row.get("kind")}, weeks
                )
                due = when["start_date"]
            else:
                due = schedule.week_due_date(start, row.get("teaching_week"))
            if due is not None:
                due = due_end = schedule.monday_of(due)
            inferred = due is not None
        out.append(
            {
                "assessment_id": row["assessment_id"],
                "module_id": row["module_id"],
                "module_code": module["module_code"],
                "module_name": module.get("name") or module["module_code"],
                "name": row["name"],
                "kind": row.get("kind") or "other",
                "teaching_week": row.get("teaching_week"),
                "weight_percent": float(row["weight_percent"]) if row.get("weight_percent") is not None else None,
                "format": row.get("format") or "",
                "due": due,
                "due_end": due_end,
                "inferred": inferred,
                "confirmed": bool(row.get("confirmed")),
            }
        )
    return out


def sync_milestones(user_id: str, module_ids: list[str] | None = None, tz_offset: int | None = None) -> dict:
    """Put every dated assessment on the calendar, once, and move the event of
    one whose date changed. Returns {"added": n, "moved": n, "removed": n};
    never raises, since it runs after a save the student already made.

    tz_offset is the browser's, when the caller has one (see event_day).
    """
    try:
        modules, workspaces = _modules(user_id)
        if module_ids is not None:
            modules = {k: v for k, v in modules.items() if k in module_ids}
        return _sync(user_id, modules, _assessments(modules, workspaces), tz_offset)[0]
    except Exception:
        current_app.logger.exception("Could not sync assessment markers for %s", user_id)
        return {"added": 0, "moved": 0, "removed": 0}


def _sync(user_id: str, modules: dict, assessments: list[dict], tz_offset: int | None) -> tuple[dict, list[dict]]:
    """sync_milestones' work: (counts, the events it added).

    An assessment's event is found by its assessment_id. One without an id yet
    is one of the planner's all-day markers, matched by title and given the id:
    that covers markers from before the link existed, and assessments that
    re-reading an outline wrote again under new ids.

    An event already on the right day is left where it is, so the student can
    give an exam its real time and their own notes. Only the planner's own
    description is refreshed, and a moved date keeps the event's time of day.
    The student's ordinary events are never touched.
    """
    result = {"added": 0, "moved": 0, "removed": 0}
    added: list[dict] = []
    if not modules:
        return result, added
    supabase = get_supabase_admin()
    existing = (
        supabase.table("calendar_events")
        .select(EVENT_COLUMNS)
        .eq("user_id", user_id)
        .in_("module_id", list(modules))
        .eq("source", "app")
        .execute()
        .data
    )
    linked = {e["assessment_id"]: e for e in existing if e.get("assessment_id")}
    markers: dict[str, list[dict]] = {}
    for event in existing:
        if not event.get("assessment_id") and _is_planned(event) and event.get("all_day") and event.get("type") != "Revision":
            markers.setdefault(schedule.strip_tbc(event["title"]).lower(), []).append(event)

    def remove(event: dict) -> None:
        supabase.table("calendar_events").delete().eq("event_id", event["event_id"]).eq("user_id", user_id).execute()
        google_sync.push_delete(user_id, event.get("google_event_id"))
        result["removed"] += 1

    wanted = {row["assessment_id"]: row for row in schedule.milestone_rows(assessments)}
    for assessment_id, row in wanted.items():
        event = linked.pop(assessment_id, None)
        changes: dict = {}
        title_key = schedule.strip_tbc(row["title"]).lower()
        if event is None and markers.get(title_key):
            event = markers[title_key].pop(0)
            changes["assessment_id"] = assessment_id
        if event is None:
            saved = supabase.table("calendar_events").insert({"user_id": user_id, **row}).execute().data[0]
            google_sync.push_create(user_id, saved)
            added.append(saved)
            result["added"] += 1
            continue

        due = _parse_instant(row["starts_at"]).date()
        span = _parse_instant(row["ends_at"]) - _parse_instant(row["starts_at"])
        if event.get("all_day") and _on_day(event, due, tz_offset):
            # On the right first day; a marker that spans a week must also
            # end on its last day.
            length = _parse_instant(event["ends_at"]) - _parse_instant(event["starts_at"])
            if round(length / timedelta(days=1)) != round(span / timedelta(days=1)):
                changes["ends_at"] = (_parse_instant(event["starts_at"]) + span).isoformat()
                result["moved"] += 1
        elif not _on_day(event, due, tz_offset):
            if event.get("all_day"):
                changes.update(starts_at=row["starts_at"], ends_at=row["ends_at"])
            else:
                shift = timedelta(days=(due - event_day(event, tz_offset)).days)
                changes.update(
                    starts_at=(_parse_instant(event["starts_at"]) + shift).isoformat(),
                    ends_at=(_parse_instant(event["ends_at"]) + shift).isoformat(),
                )
            result["moved"] += 1
        for field in ("title", "type"):
            if event.get(field) != row[field]:
                changes[field] = row[field]
        description = event.get("description") or ""
        if description.startswith(schedule.PLAN_TAG) and description != row["description"]:
            changes["description"] = row["description"]
        if not changes:
            continue
        updated = (
            supabase.table("calendar_events").update(changes).eq("event_id", event["event_id"]).eq("user_id", user_id).execute().data
        )
        if updated and set(changes) != {"assessment_id"}:
            google_sync.push_update(user_id, updated[0])

    # What is left marks nothing: an assessment that lost its date, or a
    # marker whose assessment is gone.
    known = {a["assessment_id"] for a in assessments}
    for assessment_id, event in linked.items():
        if assessment_id in known:
            remove(event)
    for leftover in markers.values():
        for event in leftover:
            remove(event)
    return result, added


def remove_assessment_events(user_id: str, assessment_ids: list[str]) -> None:
    """Take the calendar events of assessments that are about to be deleted,
    Google's copies included. Never raises.

    Deleting the assessment alone only unlinks its event, and one the student
    gave a time or made in the calendar would then stay behind as an ordinary
    event for an exam that no longer exists.
    """
    if not assessment_ids:
        return
    try:
        supabase = get_supabase_admin()
        events = (
            supabase.table("calendar_events")
            .select("event_id, google_event_id")
            .eq("user_id", user_id)
            .in_("assessment_id", assessment_ids)
            .execute()
            .data
        )
        for event in events:
            supabase.table("calendar_events").delete().eq("event_id", event["event_id"]).eq("user_id", user_id).execute()
            google_sync.push_delete(user_id, event.get("google_event_id"))
    except Exception:
        current_app.logger.exception("Could not remove assessment events for %s", user_id)


def _mastery(user_id: str, modules: dict) -> list[dict]:
    """topic_mastery rows labelled with the week's lecture topic."""
    if not modules:
        return []
    supabase = get_supabase_admin()
    rows = supabase.table("topic_mastery").select("module_id, teaching_week, mastery").eq("user_id", user_id).execute().data
    rows = [r for r in rows if r["module_id"] in modules]
    weeks = (
        supabase.table("module_weeks")
        .select("module_id, teaching_week, lecture_topic")
        .in_("module_id", list(modules))
        .execute()
        .data
    )
    topic_of = {(w["module_id"], w["teaching_week"]): w.get("lecture_topic") for w in weeks}
    out = []
    for row in rows:
        module = modules[row["module_id"]]
        out.append(
            {
                "module_id": row["module_id"],
                "module_code": module["module_code"],
                "module_name": module.get("name") or module["module_code"],
                "teaching_week": row.get("teaching_week"),
                "topic": topic_of.get((row["module_id"], row.get("teaching_week"))),
                "mastery": float(row["mastery"]) if row.get("mastery") is not None else None,
            }
        )
    return out


def events_between(
    user_id: str,
    start: datetime,
    end: datetime,
    types: tuple[str, ...] | None = None,
    workspace_id: str | None = None,
    limit: int = 1000,
) -> list[dict]:
    """The user's events overlapping [start, end), in start order, with every
    repeating event expanded into its occurrences there (recurrence.py).

    `types` narrows it to those event types in the query itself, so a term of
    lectures cannot fill the 1000-row cap before the exams are reached.

    Two queries: a one-off event is found by its own times, but a repeating
    one only by its first, which may be months before the window.
    """
    supabase = get_supabase_admin()

    def query():
        q = supabase.table("calendar_events").select(EVENT_COLUMNS).eq("user_id", user_id)
        if types:
            q = q.in_("type", list(types))
        if workspace_id:
            q = q.eq("workspace_id", workspace_id)
        return q

    single = (
        query()
        .is_("recurrence", "null")
        .lt("starts_at", end.isoformat())
        .gt("ends_at", start.isoformat())
        .order("starts_at")
        .limit(limit)
        .execute()
        .data
    )
    repeating = query().not_.is_("recurrence", "null").lt("starts_at", end.isoformat()).limit(limit).execute().data
    return recurrence.expand(single + repeating, start, end)[:limit]


def _is_planned(event: dict) -> bool:
    return (event.get("source") or "app") == "app" and schedule.PLAN_TAG in (event.get("description") or "")


# -- routes ----------------------------------------------------------------

# How the Deadlines page labels each row (src/types.ts DeadlineType).
DEADLINE_LABELS = {"quiz": "Exam", "midterm": "Exam", "final": "Exam"}
EVENT_DEADLINE_LABELS = {"Exam": "Exam", "Quiz": "Exam", "Deadline": "Assignment"}
# The calendar event types the Deadlines page lists (routes/calendar.py
# EVENT_TYPES): the ones a student sits or hands in.
DEADLINE_EVENT_TYPES = tuple(EVENT_DEADLINE_LABELS)


def _tz_offset() -> int:
    try:
        value = int(request.args.get("tz_offset_minutes", "0"))
    except ValueError:
        return 0
    return max(-14 * 60, min(14 * 60, value))


@bp.get("/api/deadlines")
@require_auth
def deadlines():
    """Bearer token; ?tz_offset_minutes= -> {deadlines}: dated assessments from
    every module's plan, plus the calendar events saved with the type Quiz,
    Exam or Deadline (including Google's), soonest first.

    `type` is the page's coarse label (Exam or Assignment); `event_type` is
    the type as it was saved, so a Quiz can be told from an Exam. Calendar
    rows also carry starts_at, ends_at and all_day.

    tz_offset_minutes is the browser's offset from UTC (minutes to ADD to UTC,
    i.e. -getTimezoneOffset()), so an event's `date` is the student's day
    rather than UTC's: an all-day deadline starts at local midnight, which in
    Singapore is still the day before in UTC.

    An assessment that already has its milestone on the calendar appears once,
    as the assessment, so the planner's markers never show up as duplicates.
    """
    tz_offset = timedelta(minutes=_tz_offset())
    try:
        modules, workspaces = _modules(g.user_id)
        assessments = _assessments(modules, workspaces)
        now = datetime.now(timezone.utc)
        events = events_between(
            g.user_id,
            now - timedelta(days=1),
            now + timedelta(days=DEADLINE_HORIZON_DAYS),
            types=DEADLINE_EVENT_TYPES,
        )
    except Exception:
        current_app.logger.exception("Could not load deadlines for %s", g.user_id)
        return _error("Unable to load your deadlines. Please try again.", 502)

    today = now.date()
    out = []
    seen: set[tuple[str, str]] = set()
    for item in assessments:
        if item["due"] is None or item["due"] < today - timedelta(days=1):
            continue
        key = (f"{item['module_code']} {item['name']}".lower(), item["due"].isoformat())
        seen.add(key)
        out.append(
            {
                "id": item["assessment_id"],
                "name": f"{item['module_code']} {item['name']}",
                "type": DEADLINE_LABELS.get(item["kind"], "Assignment"),
                "event_type": schedule.MILESTONE_TYPES.get(item["kind"], "Deadline"),
                "date": item["due"].isoformat(),
                "starts_at": None,
                "ends_at": None,
                "all_day": True,
                "module_id": item["module_id"],
                "module_code": item["module_code"],
                "weight_percent": item["weight_percent"],
                "inferred": item["inferred"],
                "confirmed": item["confirmed"],
                "source": "plan",
            }
        )
    for event in events:
        label = EVENT_DEADLINE_LABELS.get(event.get("type") or "")
        if not label:
            continue
        # An assessment's own event is already listed above, as the assessment.
        if event.get("assessment_id"):
            continue
        starts_at = _parse_instant(event["starts_at"])
        day = (starts_at + tz_offset).date().isoformat()
        # The planner's markers sit at midnight UTC, whatever the offset.
        if {(event["title"].lower(), day), (event["title"].lower(), starts_at.date().isoformat())} & seen:
            continue
        out.append(
            {
                # One row per occurrence of a repeating event, so each needs
                # its own id.
                "id": event["event_id"] + (f"@{event['occurrence_start']}" if event.get("occurrence_start") else ""),
                "name": event["title"],
                "type": label,
                "event_type": event["type"],
                "date": day,
                "starts_at": event["starts_at"],
                "ends_at": event["ends_at"],
                "all_day": bool(event.get("all_day")),
                "module_id": event.get("module_id"),
                "module_code": modules.get(event.get("module_id") or "", {}).get("module_code"),
                "weight_percent": None,
                "inferred": False,
                "confirmed": True,
                "source": event.get("source") or "app",
            }
        )
    out.sort(key=lambda d: (d["date"], d["name"]))
    return _no_store({"deadlines": out})


@bp.post("/api/schedule/generate")
@require_auth
def generate():
    """{days?, block_minutes?, day_start_hour?, day_end_hour?, tz_offset_minutes?}
    -> {events, milestones, removed, queue}.

    Replaces the planner's own future revision blocks with a fresh set and
    makes sure every dated assessment has its marker on the calendar. The
    student's own events and anything from Google are never touched.

    tz_offset_minutes is the browser's offset from UTC (minutes to ADD to UTC
    to get local time, i.e. -getTimezoneOffset()), so "9am to 9pm" means the
    student's day, not the server's.
    """
    body = request.get_json(silent=True) or {}

    def _int(key, default, lo, hi):
        value = body.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        return int(min(max(value, lo), hi))

    days = _int("days", schedule.DEFAULT_DAYS, 1, MAX_DAYS)
    day_start = _int("day_start_hour", schedule.DEFAULT_DAY_START, 0, 23)
    day_end = _int("day_end_hour", schedule.DEFAULT_DAY_END, 1, 24)
    tz_offset = _int("tz_offset_minutes", 0, -14 * 60, 14 * 60)
    if day_end <= day_start:
        return _error("day_end_hour must be after day_start_hour.", 400)

    profile = _profile_row(g.user) or {}
    goal = profile.get("daily_goal_minutes")
    block = _int("block_minutes", goal if isinstance(goal, int) and goal > 0 else schedule.DEFAULT_BLOCK_MINUTES, 15, MAX_BLOCK_MINUTES)
    if block > (day_end - day_start) * 60:
        block = (day_end - day_start) * 60

    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=days + 1)
    try:
        modules, workspaces = _modules(g.user_id)
        assessments = _assessments(modules, workspaces)
        mastery = _mastery(g.user_id, modules)
        # Every dated assessment gets its event first, so the blocks below
        # are planned around them.
        try:
            milestones = [_public(row) for row in _sync(g.user_id, modules, assessments, tz_offset)[1]]
        except Exception:
            current_app.logger.exception("Could not sync assessment markers for %s", g.user_id)
            milestones = []
        existing = events_between(g.user_id, now - timedelta(days=1), now + timedelta(days=DEADLINE_HORIZON_DAYS))
    except Exception:
        current_app.logger.exception("Could not read the planner's inputs for %s", g.user_id)
        return _error("Unable to build your schedule. Please try again.", 502)

    supabase = get_supabase_admin()

    # 1. The planner's own future revision blocks go, so the new set replaces
    #    rather than stacks. Blocks already in the past are kept as history.
    stale = [
        e for e in existing
        if _is_planned(e) and e.get("type") == "Revision" and _parse_instant(e["starts_at"]) >= now
    ]
    removed = 0
    for event in stale:
        try:
            supabase.table("calendar_events").delete().eq("event_id", event["event_id"]).eq("user_id", g.user_id).execute()
            google_sync.push_delete(g.user_id, event.get("google_event_id"))
            removed += 1
        except Exception:
            current_app.logger.exception("Could not remove planned block %s", event["event_id"])
    kept = [e for e in existing if e["event_id"] not in {s["event_id"] for s in stale}]

    # 2. The revision blocks themselves, around everything that is left.
    busy = [(_parse_instant(e["starts_at"]), _parse_instant(e["ends_at"])) for e in kept if _parse_instant(e["starts_at"]) < horizon]
    planned = schedule.plan_revision(
        assessments=assessments,
        mastery=mastery,
        busy=busy,
        now=now,
        days=days,
        block_minutes=block,
        day_start_hour=day_start,
        day_end_hour=day_end,
        tz_offset_minutes=tz_offset,
    )
    events = []
    for row in planned:
        try:
            saved = supabase.table("calendar_events").insert({"user_id": g.user_id, **row}).execute().data[0]
            google_sync.push_create(g.user_id, saved)
            events.append(_public(saved))
        except Exception:
            current_app.logger.exception("Could not save a planned block for %s", g.user_id)

    queue = schedule.build_queue(assessments, mastery, (now + timedelta(minutes=tz_offset)).date())
    return _no_store(
        {
            "events": events,
            "milestones": milestones,
            "removed": removed,
            "block_minutes": block,
            # Why these topics, for the UI to explain the plan.
            "queue": [
                {k: q[k] for k in ("module_code", "module_name", "teaching_week", "topic", "mastery", "assessment", "score")}
                for q in queue[:10]
            ],
        }
    )


def _public(row: dict) -> dict:
    return {key: row[key] for key in EVENT_COLUMNS.replace(" ", "").split(",") if key in row}
