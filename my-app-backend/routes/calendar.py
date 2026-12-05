"""Calendar routes: the events the app owns.

CalendarView asks for one visible range at a time (a month, a week, a day) and
gets back ONE merged list. The backend owns the Google relationship: it holds
the refresh token, mirrors the student's Google events into calendar_events,
and writes events created here back to their calendar. The frontend does not
merge anything and does not talk to Google -- `source` is the only thing that
distinguishes where an event came from, and it is a label, not a branch.

(Earlier revisions of this file said Google events were fetched by the browser
and never stored. They are not: a browser cannot hold a refresh token, so the
student would re-consent roughly hourly and nothing would sync with the page
shut. See google_calendar.py and google_sync.py.)

Like dashboard.py, Supabase is queried with the secret key (Auth0 means
Supabase cannot identify the caller), so this module is what keeps one user's
calendar out of another's: the user id comes only from the verified token, and
every read, write and delete is scoped to it. A workspace_id or module_id in a
request body is checked against that same user before it is stored.

Events imported from Google are read-only here (source="google"): the scope
lets us edit anything on the student's calendar, and a bug of ours must not be
able to delete an exam that came from the school's feed.

Routes (all Bearer-authenticated, all JSON, all under /api/calendar):
  GET    /events?start&end[&workspace_id]  -> events overlapping the range
  POST   /events                           -> create one
  PATCH  /events/<event_id>[?occurrence]   -> update the fields sent
  DELETE /events/<event_id>[?occurrence]   -> delete one; {deleted, google}

A repeating event is one row with a `recurrence` (recurrence.py). The list
returns each of its occurrences in the range, with `occurrence_start` naming
which one it is. A PATCH that names an occurrence moves the whole series by as
much as that occurrence moved; a DELETE that names one skips just that day.

An exam, quiz or deadline on a module is also an assessment in Course info
(routes/plan.py). Creating one here creates that row, moving or renaming it
updates the row, and deleting it needs ?assessment=delete, which removes both.
Writes take ?tz_offset_minutes= so a timed event lands on the student's day.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from flask import Blueprint, current_app, g, jsonify, request

import google_calendar as gcal
import google_sync
import recurrence
import routes.schedule as schedule_routes
import schedule
from auth import require_auth
from supabase_client import get_supabase_admin

bp = Blueprint("calendar", __name__, url_prefix="/api/calendar")

# Explicit columns rather than "*": user_id is deliberately absent (it is
# always the caller), and a column added to the table later is not sent to the
# browser without someone deciding it should be.
EVENT_COLUMNS = (
    "event_id, workspace_id, module_id, title, description, location, "
    "starts_at, ends_at, all_day, type, color_id, source, google_event_id, "
    "assessment_id, recurrence, origin, created_at, updated_at"
)

# Fields a request body may set. Anything else is a typo worth reporting
# rather than silently dropping.
WRITABLE_FIELDS = (
    "title",
    "description",
    "location",
    "starts_at",
    "ends_at",
    "all_day",
    "type",
    "color_id",
    "workspace_id",
    "module_id",
    "google_event_id",
    "recurrence",
)

# The labels CalendarView colours each chip and dot by. Adding one means a
# migration too -- the column is an enum (see 20260923000001 and
# 20260924000000).
EVENT_TYPES = ("Lecture", "Tutorial", "Lab", "Quiz", "Exam", "Deadline", "Revision")
# Labels a frontend from before a rename may still send, and what they are now.
LEGACY_EVENT_TYPES = {"Tutor": "Tutorial"}

# An event of one of these types on a module is an assessment: it is also a
# row in Course info (routes/plan.py), and the two are kept as one. Each maps
# to assessment kinds that schedule.MILESTONE_TYPES maps straight back, so the
# next sync does not relabel the event.
ASSESSMENT_EVENT_TYPES = ("Quiz", "Exam", "Deadline")

TITLE_LIMIT = 200
DESCRIPTION_LIMIT = 5000
LOCATION_LIMIT = 300
GOOGLE_EVENT_ID_LIMIT = 200

# A visible range is a month at most, though the frontend may prefetch the
# neighbouring windows; past a year it is a bug or a scrape.
MAX_RANGE_DAYS = 400
# Cap on one response, so no range can pull the whole table.
MAX_EVENTS = 1000

# Used when a create leaves the end open.
DEFAULT_DURATION = timedelta(hours=1)
DEFAULT_ALL_DAY_DURATION = timedelta(days=1)


class _Invalid(Exception):
    """Something the caller can fix; the message is returned verbatim as 400."""


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _instant(value, field: str) -> datetime:
    """ISO-8601 string -> aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise _Invalid(f"'{field}' is required and must be an ISO-8601 timestamp")
    text = value.strip()
    if text.endswith(("Z", "z")):  # fromisoformat wants an offset
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Invalid(f"'{field}' is not a valid ISO-8601 timestamp") from None
    # No offset means the client left it off; read it as UTC rather than
    # guessing at the browser's zone.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _uuid(value, field: str) -> str:
    """Reject a malformed id here, so Postgres never sees it."""
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise _Invalid(f"'{field}' is not a valid id") from None


def _optional_text(value, field: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Invalid(f"'{field}' must be text")
    text = value.strip()
    if len(text) > limit:
        raise _Invalid(f"'{field}' is longer than {limit} characters")
    return text or None


def _owned_workspace_id(value) -> str | None:
    """The workspace id, once it is confirmed to be the caller's."""
    if value is None:
        return None
    workspace_id = _uuid(value, "workspace_id")
    owned = (
        get_supabase_admin()
        .table("workspaces")
        .select("workspace_id")
        .eq("workspace_id", workspace_id)
        .eq("user_id", g.user_id)
        .execute()
        .data
    )
    if not owned:
        # Same answer whether it does not exist or belongs to someone else:
        # the caller learns nothing about other users' rows either way.
        raise _Invalid("That workspace does not exist")
    return workspace_id


def _owned_module_id(value) -> str | None:
    """The module id, once its workspace is confirmed to be the caller's."""
    if value is None:
        return None
    module_id = _uuid(value, "module_id")
    supabase = get_supabase_admin()
    modules = (
        supabase.table("modules")
        .select("workspace_id")
        .eq("module_id", module_id)
        .execute()
        .data
    )
    if not modules:
        raise _Invalid("That module does not exist")
    owned = (
        supabase.table("workspaces")
        .select("workspace_id")
        .eq("workspace_id", modules[0]["workspace_id"])
        .eq("user_id", g.user_id)
        .execute()
        .data
    )
    if not owned:
        raise _Invalid("That module does not exist")
    return module_id


def _assessment_kind(event_type: str, title: str) -> str:
    """The assessment kind an event of this type stands for, guessed from its
    title where the type covers two; the student can correct it in Course info."""
    text = title.lower()
    if event_type == "Quiz":
        return "quiz"
    if event_type == "Exam":
        return "final" if "final" in text else "midterm"
    return "project" if "project" in text else "assignment"


def _module_code(module_id: str) -> str:
    rows = get_supabase_admin().table("modules").select("module_code").eq("module_id", module_id).execute().data
    return (rows[0].get("module_code") or "").strip() if rows else ""


def _assessment_name(title: str, code: str) -> str:
    """The event's title without its leading module code or "(T.B.C)": the
    assessment's name."""
    title = schedule.strip_tbc(title)
    if code and title.lower().startswith(code.lower() + " "):
        return title[len(code) :].strip() or title
    return title


def _assessment_title(code: str, name: str) -> str:
    """How an assessment's event is titled, the same as schedule.milestone_rows."""
    return f"{code} {name}".strip()[:TITLE_LIMIT]


def _json_body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise _Invalid("Request body must be a JSON object")
    return body


def _changes(body: dict, *, creating: bool) -> dict:
    """The row fields a create or update should write.

    On create the whole event is built; on update only the keys the client
    actually sent are touched, so a PATCH never blanks a field by leaving it
    out. Sending an explicit null does clear an optional field.
    """
    unknown = sorted(set(body) - set(WRITABLE_FIELDS))
    if unknown:
        raise _Invalid(f"Unknown field(s): {', '.join(unknown)}")

    changes: dict = {}

    if creating or "title" in body:
        title = _optional_text(body.get("title"), "title", TITLE_LIMIT)
        if not title:
            raise _Invalid("'title' is required")
        changes["title"] = title

    for field, limit in (
        ("description", DESCRIPTION_LIMIT),
        ("location", LOCATION_LIMIT),
        ("google_event_id", GOOGLE_EVENT_ID_LIMIT),
    ):
        if field in body:
            changes[field] = _optional_text(body.get(field), field, limit)

    if "type" in body:
        event_type = LEGACY_EVENT_TYPES.get(body["type"], body["type"])
        if event_type not in EVENT_TYPES:
            raise _Invalid(f"'type' must be one of: {', '.join(EVENT_TYPES)}")
        changes["type"] = event_type

    if "color_id" in body:
        # Google's own colorId, so it goes to Google unchanged; null is the
        # calendar's default colour.
        color_id = body["color_id"]
        if color_id is not None and color_id not in gcal.COLOR_IDS:
            raise _Invalid("'color_id' must be null or one of: " + ", ".join(gcal.COLOR_IDS))
        changes["color_id"] = color_id

    if creating or "all_day" in body:
        all_day = body.get("all_day", False)
        if not isinstance(all_day, bool):
            raise _Invalid("'all_day' must be true or false")
        changes["all_day"] = all_day

    if "workspace_id" in body:
        changes["workspace_id"] = _owned_workspace_id(body["workspace_id"])
    if "module_id" in body:
        changes["module_id"] = _owned_module_id(body["module_id"])

    if creating or "starts_at" in body:
        changes["starts_at"] = _instant(body.get("starts_at"), "starts_at")
    if "ends_at" in body and body["ends_at"] is not None:
        changes["ends_at"] = _instant(body["ends_at"], "ends_at")

    if "recurrence" in body:
        # Checked against the row in _resolve_recurrence, once the start and
        # any rule already stored are known.
        changes["recurrence"] = body["recurrence"]

    return changes


def _onto_series(changes: dict, existing: dict, occurrence: datetime) -> None:
    """Turn the times of one occurrence into the series' own.

    The browser sends where the occurrence it was showing now starts and ends;
    the row holds the first occurrence. Both are shifted by the gap between
    the two, so dragging next Tuesday's lecture to Wednesday moves every one.
    """
    offset = _instant(existing["starts_at"], "starts_at") - occurrence
    for field in ("starts_at", "ends_at"):
        if field in changes:
            changes[field] = changes[field] + offset


def _resolve_recurrence(changes: dict, existing: dict | None) -> None:
    """Validate `recurrence` and keep its skipped days in step with the start.

    Runs after _resolve_interval, so starts_at is final (an ISO string when it
    changed). An assessment cannot repeat: Course info holds one date for it.
    """
    stored = (existing or {}).get("recurrence")
    if "recurrence" in changes:
        try:
            rule = recurrence.clean(changes["recurrence"], stored)
        except recurrence.InvalidRecurrence as invalid:
            raise _Invalid(str(invalid)) from None
    else:
        rule = stored
    if not rule:
        return
    is_assessment = (existing or {}).get("assessment_id") or (
        changes.get("type", (existing or {}).get("type")) in ASSESSMENT_EVENT_TYPES
        and changes.get("module_id", (existing or {}).get("module_id"))
    )
    if is_assessment:
        raise _Invalid("A quiz, exam or deadline on a module is an assessment, so it cannot repeat.")
    start = changes.get("starts_at") or existing["starts_at"]
    if existing and "starts_at" in changes:
        rule = recurrence.shift_exceptions(rule, existing["starts_at"], start)
    if rule.get("until") and rule["until"] < recurrence.local_day(rule, start):
        raise _Invalid("The repeat has to end on or after the event's first day.")
    if rule != stored or "recurrence" in changes:
        changes["recurrence"] = rule


def _resolve_interval(changes: dict, existing: dict | None) -> None:
    """Fill in a missing end and reject an interval that does not move forward.

    On create an absent end means one hour, or one day for an all-day event.

    On update, moving `starts_at` without an `ends_at` carries the end along
    and keeps the duration -- dragging an event in a calendar moves it, it does
    not stretch it. An explicit `ends_at` always wins. (This used to refuse the
    move instead, but only when the new start ran past the stored end: dragging
    an event earlier quietly lengthened it, which is the same ambiguity with a
    worse outcome.)
    """
    if existing is None:
        starts_at = changes["starts_at"]
        if "ends_at" not in changes:
            duration = (
                DEFAULT_ALL_DAY_DURATION if changes.get("all_day") else DEFAULT_DURATION
            )
            changes["ends_at"] = starts_at + duration
        ends_at = changes["ends_at"]
    else:
        stored_start = _instant(existing["starts_at"], "starts_at")
        stored_end = _instant(existing["ends_at"], "ends_at")
        starts_at = changes.get("starts_at") or stored_start
        if "ends_at" in changes:
            ends_at = changes["ends_at"]
        elif "starts_at" in changes:
            ends_at = starts_at + (stored_end - stored_start)
            changes["ends_at"] = ends_at
        else:
            ends_at = stored_end

    if ends_at <= starts_at:
        raise _Invalid("'ends_at' must be after 'starts_at'")

    for field in ("starts_at", "ends_at"):
        if field in changes:
            changes[field] = changes[field].isoformat()


@bp.get("/events")
@require_auth
def list_events():
    """The caller's events overlapping [start, end), in start order.

    Overlapping, not contained: an event that began before the visible range
    and runs into it is part of what the range should draw.

    This is also where Google is polled. The window is synced into
    calendar_events first, so the list below already contains the student's
    Google events and there is no second endpoint to call. A sync failure is
    reported in `google` and never fails the request: an outage must not blank
    out someone's calendar.
    """
    try:
        start = _instant(request.args.get("start"), "start")
        end = _instant(request.args.get("end"), "end")
        if end <= start:
            raise _Invalid("'end' must be after 'start'")
        if end - start > timedelta(days=MAX_RANGE_DAYS):
            raise _Invalid(f"Range must be {MAX_RANGE_DAYS} days or shorter")
        workspace_id = (
            _owned_workspace_id(request.args["workspace_id"])
            if request.args.get("workspace_id")
            else None
        )
    except _Invalid as invalid:
        return _error(str(invalid), 400)

    # Never raises: returns a status object either way.
    google = google_sync.sync_range(g.user_id, start, end)

    try:
        events = schedule_routes.events_between(
            g.user_id, start, end, workspace_id=workspace_id, limit=MAX_EVENTS
        )
    except Exception:
        current_app.logger.exception("Calendar range query failed for %s", g.user_id)
        return _error("Unable to load your calendar. Please try again.", 502)

    return _no_store(
        jsonify(
            {
                "events": events,
                # The frontend should narrow the range rather than draw a
                # month with events silently missing from it.
                "truncated": len(events) >= MAX_EVENTS,
                # {"connected": false} or {"connected": true, "stale": true}
                # when Google could not be reached this time.
                "google": google,
            }
        )
    )


@bp.post("/events")
@require_auth
def create_event():
    """Create one event for the caller."""
    try:
        changes = _changes(_json_body(), creating=True)
        _resolve_interval(changes, None)
        _resolve_recurrence(changes, None)
    except _Invalid as invalid:
        return _error(str(invalid), 400)
    except Exception:
        current_app.logger.exception("Calendar create failed for %s", g.user_id)
        return _error("Unable to save the event. Please try again.", 502)

    supabase = get_supabase_admin()
    assessment_id = None
    try:
        # An exam, quiz or deadline put on a module is an assessment, so it is
        # written to Course info as well and the event is tied to that row.
        if changes.get("type") in ASSESSMENT_EVENT_TYPES and changes.get("module_id"):
            code = _module_code(changes["module_id"])
            name = _assessment_name(changes["title"], code)
            assessment_id = (
                supabase.table("assessments")
                .insert(
                    {
                        "module_id": changes["module_id"],
                        "name": name,
                        "kind": _assessment_kind(changes["type"], name),
                        "due_date": schedule_routes.event_day(changes, schedule_routes.tz_offset_arg(None)).isoformat(),
                        "confirmed": True,
                    }
                )
                .execute()
                .data[0]["assessment_id"]
            )
            changes["assessment_id"] = assessment_id
            changes["title"] = _assessment_title(code, name)
        rows = supabase.table("calendar_events").insert({"user_id": g.user_id, **changes}).execute().data
    except Exception:
        current_app.logger.exception("Calendar insert failed for %s", g.user_id)
        rows = None

    if not rows:
        if assessment_id:  # no event, so no assessment either
            try:
                supabase.table("assessments").delete().eq("assessment_id", assessment_id).execute()
            except Exception:
                current_app.logger.exception("Could not undo assessment %s", assessment_id)
        return _error("Unable to save the event. Please try again.", 502)

    # The row is already saved; push_create reports a Google failure rather
    # than raising, and fills in google_event_id when it succeeds.
    google = google_sync.push_create(g.user_id, rows[0])
    return _no_store(jsonify({"event": _public(rows[0]), "google": google})), 201


@bp.patch("/events/<event_id>")
@require_auth
def update_event(event_id: str):
    """Update the fields the body carries; the rest are left as they are."""
    supabase = get_supabase_admin()
    try:
        event_id = _uuid(event_id, "event_id")
        body = _json_body()
        existing = (
            supabase.table("calendar_events")
            .select(
                "title, starts_at, ends_at, all_day, source, google_event_id, assessment_id, module_id, type, recurrence"
            )
            .eq("event_id", event_id)
            .eq("user_id", g.user_id)
            .execute()
            .data
        )
        if not existing:
            return _error("Event not found", 404)
        if existing[0]["source"] == "google":
            return _error(
                "This event comes from your Google Calendar. Edit it in Google.", 403
            )
        changes = _changes(body, creating=False)
        if not changes:
            return _error("No fields to update", 400)
        occurrence = request.args.get("occurrence")
        if occurrence and existing[0].get("recurrence"):
            _onto_series(changes, existing[0], _instant(occurrence, "occurrence"))
        _resolve_interval(changes, existing[0])
        _resolve_recurrence(changes, existing[0])
        assessment = _assessment_changes(existing[0], changes)
    except _Invalid as invalid:
        return _error(str(invalid), 400)
    except Exception:
        current_app.logger.exception("Calendar update failed for %s", g.user_id)
        return _error("Unable to save the event. Please try again.", 502)

    try:
        rows = (
            supabase.table("calendar_events")
            .update(changes)
            .eq("event_id", event_id)
            .eq("user_id", g.user_id)
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Calendar update failed for %s", g.user_id)
        return _error("Unable to save the event. Please try again.", 502)

    if not rows:  # deleted between the read and the write
        return _error("Event not found", 404)

    if assessment:
        try:
            supabase.table("assessments").update(assessment).eq("assessment_id", existing[0]["assessment_id"]).execute()
        except Exception:
            # The event is saved. Course info still has the old value, and the
            # next plan save there puts the event back to match it.
            current_app.logger.exception("Could not carry event %s over to its assessment", event_id)

    pushed = rows[0]
    if existing[0].get("recurrence") and not pushed.get("recurrence"):
        pushed = {**pushed, "stopped_repeating": True}
    google = google_sync.push_update(g.user_id, pushed)
    return _no_store(jsonify({"event": _public(rows[0]), "google": google}))


@bp.delete("/events/<event_id>")
@require_auth
def delete_event(event_id: str):
    """Delete one of the caller's events."""
    try:
        event_id = _uuid(event_id, "event_id")
    except _Invalid as invalid:
        return _error(str(invalid), 400)

    supabase = get_supabase_admin()
    try:
        # Read first: the row has to be inspected before it is gone, both to
        # refuse an imported event and to learn its Google id.
        existing = (
            supabase.table("calendar_events")
            .select("source, google_event_id, assessment_id, recurrence")
            .eq("event_id", event_id)
            .eq("user_id", g.user_id)
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Calendar delete lookup failed for %s", g.user_id)
        return _error("Unable to delete the event. Please try again.", 502)

    if not existing:
        return _error("Event not found", 404)
    if existing[0]["source"] == "google":
        return _error(
            "This event comes from your Google Calendar. Delete it in Google.", 403
        )
    occurrence = request.args.get("occurrence")
    if occurrence and existing[0].get("recurrence"):
        return _skip_occurrence(supabase, event_id, existing[0]["recurrence"], occurrence)
    # An assessment's event cannot go on its own: Course info would put it
    # straight back. The client has to say it means the assessment too.
    assessment_id = existing[0].get("assessment_id")
    if assessment_id and request.args.get("assessment") != "delete":
        response = jsonify(
            {
                "error": "This is an assessment in Course info. Deleting it removes it there too.",
                "assessment_id": assessment_id,
            }
        )
        return response, 409

    try:
        (
            supabase.table("calendar_events")
            .delete()
            .eq("event_id", event_id)
            .eq("user_id", g.user_id)
            .execute()
        )
    except Exception:
        current_app.logger.exception(
            "Calendar delete of %s raised for %s", event_id, g.user_id
        )
        # An error here does not mean the row survived. Answer from what the
        # table says now: reporting a failure for an event that is in fact
        # gone leaves it on screen until a reload, and on Google for good.
        if not _is_gone(supabase, event_id):
            return _error("Unable to delete the event. Please try again.", 502)

    # Past this point the event is gone here, so the answer is a success
    # whatever Google says; `google` carries how that half went, as it does
    # on a create or an update. An event Google kept is removed by the next
    # range fetch (google_sync._remove_orphans).
    if assessment_id:
        try:
            supabase.table("assessments").delete().eq("assessment_id", assessment_id).execute()
        except Exception:
            current_app.logger.exception("Could not delete assessment %s with its event", assessment_id)

    google = google_sync.push_delete(g.user_id, existing[0].get("google_event_id"))
    result = {"deleted": event_id, "google": google}
    if assessment_id:
        result["assessment_id"] = assessment_id
    return _no_store(jsonify(result))


def _skip_occurrence(supabase, event_id: str, rule: dict, occurrence: str):
    """Delete one occurrence of a repeating event: its day joins the skipped
    ones, and the series (here and on Google) carries on around it."""
    try:
        day = recurrence.local_day(rule, _instant(occurrence, "occurrence"))
    except _Invalid as invalid:
        return _error(str(invalid), 400)
    rule = {**rule, "exceptions": sorted({*(rule.get("exceptions") or []), day})}
    try:
        rows = (
            supabase.table("calendar_events")
            .update({"recurrence": rule})
            .eq("event_id", event_id)
            .eq("user_id", g.user_id)
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Could not skip %s of %s for %s", day, event_id, g.user_id)
        return _error("Unable to delete the event. Please try again.", 502)
    if not rows:
        return _error("Event not found", 404)
    google = google_sync.push_update(g.user_id, rows[0])
    return _no_store(
        jsonify({"deleted": event_id, "occurrence": occurrence, "event": _public(rows[0]), "google": google})
    )


def _assessment_changes(existing: dict, changes: dict) -> dict:
    """What an edit to an assessment's event means for the assessment itself.

    Adjusts `changes` too: the title is put back into its "<code> <name>"
    form. Raises _Invalid for an edit that would stop the event being an
    assessment, which is done by removing it in Course info instead.
    """
    if not existing.get("assessment_id"):
        return {}
    if "type" in changes and changes["type"] not in ASSESSMENT_EVENT_TYPES:
        raise _Invalid("This is an assessment from Course info, so it stays a quiz, exam or deadline.")
    if "module_id" in changes and changes["module_id"] != existing.get("module_id"):
        raise _Invalid("This is an assessment from Course info, so it stays with its module.")

    row: dict = {}
    if "title" in changes:
        code = _module_code(existing["module_id"]) if existing.get("module_id") else ""
        row["name"] = _assessment_name(changes["title"], code)
        changes["title"] = _assessment_title(code, row["name"])
    if "type" in changes and changes["type"] != existing.get("type"):
        row["kind"] = _assessment_kind(changes["type"], row.get("name") or "")
    if "starts_at" in changes or "all_day" in changes:
        moved = {
            "starts_at": changes.get("starts_at") or existing["starts_at"],
            "all_day": changes.get("all_day", existing.get("all_day")),
        }
        row["due_date"] = schedule_routes.event_day(moved, schedule_routes.tz_offset_arg(None)).isoformat()
    # The day is still a guess until the student moves it, and confirmed once
    # they have, so "(T.B.C)" stays on a renamed event and comes off a moved one.
    tbc = (existing.get("title") or "").endswith(schedule.TBC_SUFFIX) and "due_date" not in row
    if "title" in changes or "due_date" in row:
        code = _module_code(existing["module_id"]) if existing.get("module_id") else ""
        name = row.get("name") or _assessment_name(existing.get("title") or "", code)
        changes["title"] = schedule.milestone_title(code, name, tbc)[:TITLE_LIMIT]
    if row:
        row["confirmed"] = True
    return row


def _is_gone(supabase, event_id: str) -> bool:
    """True only when the table confirms the caller's event is no longer there."""
    try:
        return not (
            supabase.table("calendar_events")
            .select("event_id")
            .eq("event_id", event_id)
            .eq("user_id", g.user_id)
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Could not confirm the delete of %s", event_id)
        return False


def _public(row: dict) -> dict:
    """The columns a write returns. insert/update echo the whole row, and
    user_id is not the browser's business."""
    return {key: row[key] for key in EVENT_COLUMNS.replace(" ", "").split(",") if key in row}


def _no_store(response):
    """Per-user data: never let a browser or proxy serve it to someone else."""
    response.headers["Cache-Control"] = "no-store"
    return response
