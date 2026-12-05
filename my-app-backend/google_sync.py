"""Keeping calendar_events and the student's Google Calendar in step.

Two directions, both driven by ordinary API requests -- there is no background
worker. Render's free tier sleeps the service after 15 minutes idle, so a
scheduled job would not run and Google's push channels could never be renewed;
polling on the range fetch is what actually works there.

  import  -- GET /api/calendar/events syncs the requested window first, so the
             merged list it returns already has the student's Google events in
             it, mirrored into calendar_events with source='google'.
  export  -- POST/PATCH/DELETE write through to Google when the student is
             connected, and the Google id lands in google_event_id.

Mirrors are reconciled per window: an event Google no longer returns for that
window is removed from our copy. Events we wrote carry an extendedProperties
marker, so they are recognised as ours on the way back in instead of being
imported a second time. The same marker is how a delete that never reached
Google is finished: one of ours still on Google with no row left here is
removed from Google on the next poll of its window.

Nothing here is allowed to break a request. If Google is unreachable the
student still gets their own events and a flag saying the Google half is
stale -- an outage must not blank out someone's calendar.
"""

from __future__ import annotations

from datetime import datetime

from flask import current_app

import google_calendar as gcal
from supabase_client import get_supabase_admin

# The mirror columns a poll keeps up to date. type is deliberately absent: it
# is ours alone, and Google has nowhere to keep it. The colour is here, so a
# student recolouring an event in Google sees it recoloured in our app too.
MIRROR_FIELDS = ("title", "description", "location", "starts_at", "ends_at", "all_day", "color_id")


def status(integration: dict | None, **extra) -> dict:
    """The `google` object every calendar response carries."""
    if not gcal.is_connected(integration):
        # Distinguish "never connected" from "we lost the grant", so the UI can
        # say reconnect rather than connect.
        reauthorize = bool(integration and integration.get("disconnected_at"))
        return {"connected": False, **({"reauthorize": True} if reauthorize else {}), **extra}
    return {"connected": True, "email": integration.get("google_email"), **extra}


def sync_range(user_id: str, start: datetime, end: datetime) -> dict:
    """Pull [start, end) from Google into calendar_events. Never raises."""
    try:
        integration = gcal.get_integration(user_id)
    except Exception:
        current_app.logger.exception("Could not read Google integration for %s", user_id)
        return {"connected": False, "stale": True}

    if not gcal.is_connected(integration):
        return status(integration)

    try:
        token = gcal.access_token(integration)
        events = gcal.list_range(token, start, end)
    except gcal.GoogleAuthRevoked:
        # access_token has already marked the row disconnected.
        current_app.logger.info("Google access revoked for %s", user_id)
        return {"connected": False, "reauthorize": True}
    except (gcal.GoogleUnavailable, gcal.GoogleSyncTokenExpired, gcal.GoogleConfigError) as exc:
        current_app.logger.warning("Google sync failed for %s: %s", user_id, exc)
        return status(integration, stale=True)

    try:
        orphans = _reconcile(user_id, integration, events, start, end)
    except Exception:
        current_app.logger.exception("Could not reconcile Google events for %s", user_id)
        return status(integration, stale=True)

    _remove_orphans(user_id, token, orphans)
    return status(integration)


def _reconcile(
    user_id: str, integration: dict, events: list[dict], start: datetime, end: datetime
) -> list[dict]:
    """Make our mirrors match what Google just said about this window.

    Returns the Google events that are ours but matched no row of this
    student's, for _remove_orphans to look at.
    """
    supabase = get_supabase_admin()
    tz_name = integration.get("calendar_timezone")

    incoming: dict[str, dict] = {}
    cancelled: set[str] = set()
    ours: dict[str, dict] = {}

    for event in events:
        google_id = event.get("id")
        if not google_id:
            continue
        if event.get("status") == "cancelled":
            # Deleted on Google (or an exception to a recurrence): the mirror
            # goes with it.
            cancelled.add(google_id)
            continue
        row = gcal.to_row(event, tz_name)
        if not row:
            continue
        if gcal.is_ours(event):
            # One of ours. It still gets updated from Google -- the student
            # moving it there has to show up here -- but it must never be
            # INSERTED from Google: that would resurrect an event they deleted
            # in our app, and it would arrive labelled source="google", which
            # would make their own event read-only.
            ours[google_id] = event
        incoming[google_id] = row

    # Look the mirrors up by Google id rather than by window: an event the
    # student dragged into this window still has its row at the old time.
    known_ids = list(incoming | {gid: None for gid in cancelled})
    existing: dict[str, dict] = {}
    for chunk in _chunks(known_ids, 100):
        rows = (
            supabase.table("calendar_events")
            .select("event_id, google_event_id, source, " + ", ".join(MIRROR_FIELDS))
            .eq("user_id", user_id)
            .in_("google_event_id", chunk)
            .execute()
            .data
        )
        existing.update({r["google_event_id"]: r for r in rows})

    # 1. Deleted on Google. This takes our own events with it: the student
    #    deleting an event in Google means it is gone, and the two calendars
    #    are supposed to agree. Only an explicit "cancelled" does this -- see
    #    step 2 for why absence must not.
    doomed = [row["event_id"] for google_id, row in existing.items() if google_id in cancelled]

    # 2. Imported events in this window Google did not mention at all: deleted
    #    while we were not looking, or moved out of the window. Scoped to
    #    source="google" deliberately -- an app event missing from a window has
    #    usually just been moved elsewhere in time, and deleting it would lose
    #    the only copy rather than a mirror we can rebuild.
    seen = set(incoming) | cancelled
    stale_rows = (
        supabase.table("calendar_events")
        .select("event_id, google_event_id")
        .eq("user_id", user_id)
        .eq("source", "google")
        .lt("starts_at", end.isoformat())
        .gt("ends_at", start.isoformat())
        .execute()
        .data
    )
    doomed += [r["event_id"] for r in stale_rows if r["google_event_id"] not in seen]

    for chunk in _chunks(doomed, 100):
        supabase.table("calendar_events").delete().eq("user_id", user_id).in_("event_id", chunk).execute()

    # 3. Insert what is new, update whatever actually changed -- including our
    #    own events, so an edit made in Google lands here too. Only
    #    MIRROR_FIELDS are written, so `source`, `type` and the workspace and
    #    module links survive a sync.
    fresh = []
    orphans = []
    for google_id, row in incoming.items():
        current = existing.get(google_id)
        if current is None:
            if google_id in ours:
                # Our row is gone; Google's echo must not rebuild it.
                orphans.append(ours[google_id])
                continue
            fresh.append({"user_id": user_id, **row})
            continue
        row = _keep_app_colour(current, row)
        if _differs(current, row):
            supabase.table("calendar_events").update(
                {field: row[field] for field in MIRROR_FIELDS}
            ).eq("event_id", current["event_id"]).execute()

    for chunk in _chunks(fresh, 100):
        supabase.table("calendar_events").insert(chunk).execute()

    return orphans


def _remove_orphans(user_id: str, token: str, events: list[dict]) -> None:
    """Finish deletes that never reached Google. Never raises.

    `events` are ours by their marker but matched none of this student's rows
    by Google id. Deleting an event here removes the row first and tells
    Google second, so when that second step is lost the event stays on Google
    with nothing left to delete it -- except this, on the next poll.

    An event is only removed once its row is confirmed gone, and that check is
    deliberately not scoped to the student: the id is unique across the table,
    and a row that survives under any account means the event is not an orphan
    (a second account connected to the same Google calendar, say, or a row
    whose Google id was never stored). Those are left exactly as they are.
    """
    # A list per id: once the student makes one of ours repeat in Google,
    # every instance of it carries the same marker.
    by_app_id: dict[str, list[dict]] = {}
    for event in events:
        app_id = gcal.app_event_id(event)
        if app_id:
            by_app_id.setdefault(app_id, []).append(event)
    if not by_app_id:
        return
    try:
        supabase = get_supabase_admin()
        alive: set[str] = set()
        for chunk in _chunks(list(by_app_id), 100):
            rows = supabase.table("calendar_events").select("event_id").in_("event_id", chunk).execute().data
            alive.update(r["event_id"] for r in rows)
    except Exception:
        current_app.logger.exception("Could not check orphaned Google events for %s", user_id)
        return

    for app_id, orphaned in by_app_id.items():
        if app_id in alive:
            continue
        for event in orphaned:
            try:
                gcal.delete_event(token, event["id"])
                current_app.logger.info(
                    "Removed Google event %s for %s: its event here was deleted", event["id"], user_id
                )
            except Exception as exc:
                current_app.logger.warning("Could not remove orphaned Google event for %s: %s", user_id, exc)


def forget_mirrors(user_id: str) -> None:
    """Drop every event imported from Google, for a disconnect.

    Nothing would keep them up to date afterwards, and they are read-only
    here, so the student could not remove them either. The student's own
    events stay, links and all: reconnecting the same account then picks up
    where it left off, and push_update copes with a link that went stale.
    """
    get_supabase_admin().table("calendar_events").delete().eq("user_id", user_id).eq(
        "source", "google"
    ).execute()


def _keep_app_colour(current: dict, incoming: dict) -> dict:
    """`incoming`, with our own colour kept when Google only echoes its stand-in.

    Colours "12" to "24" are sent to Google as the nearest colour an event can
    have (gcal.APP_COLOR_GOOGLE_FALLBACK), so that stand-in coming back is not
    a change and must not overwrite the colour the student chose here. Any
    other colour means they recoloured the event in Google, and Google wins.
    """
    ours = current.get("color_id")
    if ours in gcal.APP_COLOR_GOOGLE_FALLBACK and incoming.get("color_id") == gcal.google_color_id(ours):
        return {**incoming, "color_id": ours}
    return incoming


def _differs(current: dict, incoming: dict) -> bool:
    """Compare the mirror fields, with timestamps compared as instants.

    Postgres and Google spell the same moment differently ("+00:00" against
    "Z", trailing zeroes), so a string comparison alone would rewrite every
    row on every poll.
    """
    for field in MIRROR_FIELDS:
        old, new = current.get(field), incoming.get(field)
        if field in ("starts_at", "ends_at"):
            try:
                if gcal.parse_instant(old) != gcal.parse_instant(new):
                    return True
                continue
            except (ValueError, TypeError, AttributeError):
                return True
        if old != new:
            return True
    return False


def _chunks(items: list, size: int):
    for index in range(0, len(items), size):
        yield items[index : index + size]


# -- write-through --------------------------------------------------------


def _connected_token(user_id: str) -> tuple[dict, str] | None:
    """(integration, access token) when the student is connected, else None."""
    try:
        integration = gcal.get_integration(user_id)
    except Exception:
        current_app.logger.exception("Could not read Google integration for %s", user_id)
        return None
    if not gcal.is_connected(integration):
        return None
    try:
        return integration, gcal.access_token(integration)
    except gcal.GoogleAuthRevoked:
        current_app.logger.info("Google access revoked for %s", user_id)
        return None
    except (gcal.GoogleUnavailable, gcal.GoogleConfigError) as exc:
        current_app.logger.warning("Google token unavailable for %s: %s", user_id, exc)
        return None


def push_create(user_id: str, row: dict) -> dict:
    """Create the event on Google. Returns {"synced": bool, "reason": ...}.

    `reason` is always present when synced is false: "not_connected" (no
    Google account linked) or "unavailable" (linked, but Google could not be
    reached). The frontend needs the difference to word its message.

    The local row is already saved, so a Google failure is reported, not
    raised: losing the student's event because Google blinked is worse than
    an event that syncs on the next write.
    """
    connected = _connected_token(user_id)
    if connected is None:
        return {"synced": False, "connected": False, "reason": "not_connected"}
    integration, token = connected
    try:
        created = gcal.insert_event(token, gcal.to_google(row, integration.get("calendar_timezone")))
    except Exception as exc:
        current_app.logger.warning("Google create failed for %s: %s", user_id, exc)
        return {"synced": False, "connected": True, "reason": "unavailable"}

    google_id = created.get("id")
    if google_id:
        try:
            get_supabase_admin().table("calendar_events").update(
                {"google_event_id": google_id}
            ).eq("event_id", row["event_id"]).eq("user_id", user_id).execute()
            row["google_event_id"] = google_id
        except Exception:
            current_app.logger.exception("Could not store Google id for event %s", row["event_id"])
    return {"synced": True, "connected": True}


def push_update(user_id: str, row: dict) -> dict:
    google_id = row.get("google_event_id")
    if not google_id:
        # Never made it to Google (created while disconnected, or a failed
        # create): treat this edit as the create.
        return push_create(user_id, row)
    connected = _connected_token(user_id)
    if connected is None:
        return {"synced": False, "connected": False, "reason": "not_connected"}
    integration, token = connected
    try:
        patched = gcal.patch_event(token, google_id, gcal.to_google(row, integration.get("calendar_timezone")))
    except Exception as exc:
        current_app.logger.warning("Google update failed for %s: %s", user_id, exc)
        return {"synced": False, "connected": True, "reason": "unavailable"}
    if patched is None:
        # The id points at nothing in this Google account -- typically the
        # student disconnected and came back with a different one. The link
        # is kept across a disconnect so reconnecting the same account does
        # not duplicate every event; this is where a stale one is replaced.
        row["google_event_id"] = None
        return push_create(user_id, row)
    return {"synced": True, "connected": True}


def push_delete(user_id: str, google_event_id: str | None) -> dict:
    if not google_event_id:
        # Never reached Google, so there is nothing there to delete.
        return {"synced": False, "connected": False, "reason": "never_synced"}
    connected = _connected_token(user_id)
    if connected is None:
        return {"synced": False, "connected": False, "reason": "not_connected"}
    _, token = connected
    try:
        gcal.delete_event(token, google_event_id)
    except Exception as exc:
        current_app.logger.warning("Google delete failed for %s: %s", user_id, exc)
        return {"synced": False, "connected": True, "reason": "unavailable"}
    return {"synced": True, "connected": True}
