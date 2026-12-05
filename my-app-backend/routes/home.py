"""The home dashboard, in one request.

  GET /api/home?tz_offset_minutes=  -> everything the Home page draws
  GET /api/notifications/week?tz_offset_minutes=  -> this week's to-dos
  GET /api/streak?tz_offset_minutes=  -> the study streak, for the top bar

Reads what the rest of the backend already keeps and shapes it for a single
student's dashboard: the stat tiles, a fortnight of activity for the
sparklines, today's agenda, the next deadlines, the weakest topics Protege
wants to resurface, the mastery board and the recent uploads. One call so
the page lands at once rather than tile by tile.

tz_offset_minutes is the browser's offset (minutes to add to UTC), so "today"
and the streak are the student's days, not the server's.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request

import progress
from auth import _profile_row, require_auth
from routes.evaluation import _mastery_rows, _weak_questions
from routes.schedule import _assessments, events_between, _modules, _parse_instant, local_day
from routes.schedule import tz_offset_arg as _tz_offset
from schedule import PLAN_TAG
from supabase_client import get_supabase_admin

bp = Blueprint("home", __name__)

ACTIVITY_DAYS = 14
UPCOMING_LIMIT = 5
RESURFACE_LIMIT = 5
RECENT_MATERIALS = 6
# How many attempts to walk for the activity series and streak; plenty for a
# semester of quizzing.
ATTEMPT_WINDOW = 2000


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


def activity_series(days: list[date], today: date, span: int = ACTIVITY_DAYS) -> list[dict]:
    """Per-day counts for the last `span` days, oldest first. `days` is one
    entry per answer or session, as local dates."""
    counts: dict[date, int] = {}
    for d in days:
        counts[d] = counts.get(d, 0) + 1
    out = []
    for back in range(span - 1, -1, -1):
        day = today - timedelta(days=back)
        out.append({"date": day.isoformat(), "count": counts.get(day, 0)})
    return out


def streak_days(days: set[date], today: date) -> int:
    """Consecutive days with any study, counting back from today; a streak that
    ends yesterday still stands, since today may not be over."""
    if not days:
        return 0
    start = today if today in days else today - timedelta(days=1)
    if start not in days:
        return 0
    n = 0
    cursor = start
    while cursor in days:
        n += 1
        cursor -= timedelta(days=1)
    return n


def _study_days(user_id: str, tz_offset: int) -> tuple[list[date], list[date]]:
    """(answer days, teach-back days), one entry per attempt and per completed session."""
    supabase = get_supabase_admin()
    attempts = (
        supabase.table("attempts")
        .select("answered_at")
        .eq("user_id", user_id)
        .order("answered_at", desc=True)
        .limit(ATTEMPT_WINDOW)
        .execute()
        .data
    )
    sessions = (
        supabase.table("protege_sessions")
        .select("updated_at")
        .eq("user_id", user_id)
        .eq("status", "complete")
        .order("updated_at", desc=True)
        .limit(500)
        .execute()
        .data
    )
    answers = [local_day(_parse_instant(a["answered_at"]), tz_offset) for a in attempts if a.get("answered_at")]
    taught = [local_day(_parse_instant(s["updated_at"]), tz_offset) for s in sessions if s.get("updated_at")]
    return answers, taught


def streak_summary(days: list[date], today: date) -> dict:
    """The top bar's streak: the run of study days, every study day so far,
    whether today counts yet, and the last seven days oldest first."""
    studied = set(days)
    return {
        "streak_days": streak_days(studied, today),
        "study_days_total": len(studied),
        "studied_today": today in studied,
        "last7": activity_series(days, today, span=7),
    }


def _recent_materials(modules: dict) -> list[dict]:
    if not modules:
        return []
    rows = (
        get_supabase_admin()
        .table("module_contents")
        .select("content_id, module_id, content_type, title, week_number, summary, created_at, documents(original_filename, page_count)")
        .in_("module_id", list(modules))
        .order("created_at", desc=True)
        .limit(RECENT_MATERIALS)
        .execute()
        .data
    )
    out = []
    for row in rows:
        docs = row.get("documents") or []
        doc = docs[0] if docs else {}
        module = modules.get(row["module_id"], {})
        out.append(
            {
                "content_id": row["content_id"],
                "module_id": row["module_id"],
                "module_code": module.get("module_code"),
                "content_type": row["content_type"],
                "title": doc.get("original_filename") or row["title"],
                "week_number": row.get("week_number"),
                "summary": row.get("summary") or "",
                "pages": doc.get("page_count"),
                "created_at": row["created_at"],
            }
        )
    return out


def _counts(user_id: str, modules: dict) -> dict:
    supabase = get_supabase_admin()
    if not modules:
        return {"materials": 0, "outcomes_done": 0, "outcomes_total": 0, "decks": 0}
    ids = list(modules)
    materials = supabase.table("module_contents").select("content_id", count="exact").in_("module_id", ids).execute()
    outcomes = (
        supabase.table("learning_outcomes")
        .select("module_id, completed")
        .in_("module_id", ids)
        .neq("status", "dismissed")
        .execute()
        .data
    )
    decks = supabase.table("questions").select("module_id").in_("module_id", ids).execute().data
    return {
        "materials": materials.count or 0,
        "outcomes_done": sum(1 for o in outcomes if o.get("completed")),
        "outcomes_total": len(outcomes),
        "decks": len({q["module_id"] for q in decks}),
    }


def _resurface(mastery: list[dict], weak_questions: list[dict], modules: dict) -> list[dict]:
    """The weakest module-weeks, with the question most recently missed in each,
    for the "Protege wants to revisit" list. Weakest first, as _mastery_rows
    already orders them."""
    missed_by_module: dict[str, dict] = {}
    for q in weak_questions:
        missed_by_module.setdefault(q["module_id"], q)
    out = []
    for row in mastery:
        if row["state"] == "Mastered":
            continue
        module = modules.get(row["module_id"], {})
        missed = missed_by_module.get(row["module_id"])
        out.append(
            {
                "module_id": row["module_id"],
                "module_code": row["module_code"],
                "module_name": module.get("name") or row["module_code"],
                "teaching_week": row["teaching_week"],
                "label": row["label"],
                "percent": row["percent"],
                "state": row["state"],
                "sources": row["sources"],
                "missed": missed["prompt"] if missed else None,
            }
        )
        if len(out) >= RESURFACE_LIMIT:
            break
    return out


@bp.get("/api/streak")
@require_auth
def streak():
    """{streak_days, study_days_total, studied_today, last7}; a day counts once
    a quiz question is answered or a teach-back finished that day."""
    tz_offset = _tz_offset()
    today = local_day(datetime.now(timezone.utc), tz_offset)
    try:
        answers, taught = _study_days(g.user_id, tz_offset)
    except Exception:
        current_app.logger.exception("Could not read the streak for %s", g.user_id)
        return jsonify({"error": "Unable to load your streak."}), 502
    return _no_store(streak_summary(answers + taught, today))


@bp.get("/api/home")
@require_auth
def home():
    tz_offset = _tz_offset()
    now = datetime.now(timezone.utc)
    today = local_day(now, tz_offset)
    day_start = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc) - timedelta(minutes=tz_offset)
    day_end = day_start + timedelta(days=1)
    week_start = today - timedelta(days=6)

    try:
        user_id = g.user_id
        user = g.user
        # Each read is a round trip to Supabase; a dozen in a row is what made
        # this page slow. They do not depend on each other beyond the module
        # list, so they run together.
        with ThreadPoolExecutor(max_workers=8) as pool:
            f_profile = pool.submit(_profile_row, user)
            f_modules = pool.submit(_modules, user_id)
            f_days = pool.submit(_study_days, user_id, tz_offset)
            f_mastery = pool.submit(_mastery_rows, user_id)
            f_weak = pool.submit(_weak_questions, user_id)
            f_today = pool.submit(events_between, user_id, day_start, day_end)
            f_ahead = pool.submit(events_between, user_id, now, now + timedelta(days=ACTIVITY_DAYS))
            modules, workspaces = f_modules.result()
            f_counts = pool.submit(_counts, user_id, modules)
            f_assess = pool.submit(_assessments, modules, workspaces)
            f_recent = pool.submit(_recent_materials, modules)
            profile = f_profile.result() or {}
            answers, taught = f_days.result()
            mastery = f_mastery.result()
            weak = f_weak.result()
            today_events = f_today.result()
            ahead = f_ahead.result()
            counts = f_counts.result()
            assessments = f_assess.result()
            recent = f_recent.result()
    except Exception:
        current_app.logger.exception("Could not build the home page for %s", g.user_id)
        return jsonify({"error": "Unable to load your dashboard. Please try again."}), 502

    study_days = set(answers) | set(taught)
    scores = [r["score"] for r in mastery]
    stats = {
        "modules": len(modules),
        **counts,
        "topics_mastered": sum(1 for r in mastery if r["state"] == "Mastered"),
        "topics_learning": sum(1 for r in mastery if r["state"] == "Learning"),
        "topics_new": sum(1 for r in mastery if r["state"] == "New"),
        "average_mastery": round(sum(scores) / len(scores) * 100) if scores else 0,
        "attempts_week": sum(1 for d in answers if d >= week_start),
        "sessions_week": sum(1 for d in taught if d >= week_start),
        "streak_days": streak_days(study_days, today),
        "study_days_total": len(study_days),
    }

    upcoming = []
    for item in assessments:
        if item["due"] and item["due"] >= today:
            upcoming.append(
                {
                    "id": item["assessment_id"],
                    "name": f"{item['module_code']} {item['name']}",
                    "kind": item["kind"],
                    "date": item["due"].isoformat(),
                    "days": (item["due"] - today).days,
                    "weight_percent": item["weight_percent"],
                    "module_id": item["module_id"],
                }
            )
    upcoming.sort(key=lambda u: (u["date"], u["name"]))

    # Assessments the plan knows about but cannot place: no date, and no
    # semester start to turn the week into one. These are what the student
    # must fill in for the calendar and the planner to work.
    undated = [
        {
            "id": item["assessment_id"],
            "module_id": item["module_id"],
            "module_code": item["module_code"],
            "name": item["name"],
            "kind": item["kind"],
            "teaching_week": item["teaching_week"],
            "weight_percent": item["weight_percent"],
            "format": item["format"],
        }
        for item in assessments
        if item["due"] is None
    ]
    undated.sort(key=lambda u: (u["teaching_week"] or 99, u["module_code"], u["name"]))

    next_block = next(
        (
            e
            for e in ahead
            if e.get("type") == "Revision" and PLAN_TAG in (e.get("description") or "") and _parse_instant(e["starts_at"]) >= now
        ),
        None,
    )

    return _no_store(
        {
            "profile": {
                "full_name": profile.get("full_name"),
                "email": profile.get("user_email"),
                "school": profile.get("school"),
                "year_of_study": profile.get("year_of_study"),
                "daily_goal_minutes": profile.get("daily_goal_minutes"),
            },
            "stats": stats,
            "activity": activity_series(answers + taught, today),
            "today": today_events,
            "next_block": next_block,
            "upcoming": upcoming[:UPCOMING_LIMIT],
            "undated": undated,
            "resurface": _resurface(mastery, weak, modules),
            "mastery": mastery,
            "recent_materials": recent,
            "modules": [
                {"module_id": m["module_id"], "module_code": m["module_code"], "name": m.get("name") or m["module_code"]}
                for m in modules.values()
            ],
        }
    )


# Calendar event types that are something due, not just something on.
DUE_EVENT_TYPES = {"Deadline", "Quiz", "Exam"}


def _weeks_text(weeks: list[int]) -> str:
    return ("week " if len(weeks) == 1 else "weeks ") + ", ".join(str(w) for w in weeks)


def study_todos(modules: dict, by_module: dict, sunday: date) -> list[dict]:
    """The quiz and catch-up items, from progress.load's result.

    This teaching week's quiz stays on the list until it is passed. Earlier
    weeks left undone are one line per module rather than one each, so a slow
    start does not bury the list.
    """
    items: list[dict] = []
    for module_id, state in by_module.items():
        code = modules.get(module_id, {}).get("module_code", "Module")
        current = state.get("current_week")
        week = next((w for w in state["weeks"] if w["week"] == current), None)
        if week and week["questions"] and not week["quiz"]["passed"]:
            quiz = week["quiz"]
            pass_mark = round(state["thresholds"]["quiz_pass"] * 100)
            items.append(
                {
                    "id": f"quiz:{module_id}:{current}",
                    "kind": "quiz",
                    "title": f"{code} Week {current} quiz",
                    "detail": (
                        f"{round((quiz['score'] or 0) * 100)}% so far, {pass_mark}% to pass"
                        if quiz["attempted"]
                        else "not started"
                    ),
                    "module_id": module_id,
                    "date": sunday.isoformat(),
                    "teaching_week": current,
                }
            )
        if state["behind"]:
            items.append(
                {
                    "id": f"catchup:{module_id}",
                    "kind": "catchup",
                    "title": f"{code}: catch up",
                    "detail": f"quiz for {_weeks_text(state['behind'])}",
                    "module_id": module_id,
                    "date": sunday.isoformat(),
                    "weeks": state["behind"],
                }
            )
    return items


def _progress(user_id: str, modules: dict, workspaces: dict, today: date) -> dict:
    try:
        return progress.load(user_id, modules, workspaces, today)
    except Exception:
        # Before migrations/20261013000000_week_progress.sql is applied its
        # views do not exist; the rest of the week's list still stands.
        current_app.logger.warning("Week progress unreadable; is its migration applied?")
        return {}


@bp.get("/api/notifications/week")
@require_auth
def week_todos():
    """Bearer token -> {week_start, week_end, items}: what the student has to
    do between now and Sunday, soonest first. An item leaves the list once it
    is done or its day has passed:

      deadline  an assessment due this week (a date the outline only implied
                by its week is flagged `inferred`), or a Deadline/Quiz/Exam
                event on the calendar
      revision  a revision block the planner put on the calendar
      quiz      this teaching week's quiz is not passed yet
      catchup   earlier weeks' quizzes still to do, one line per module
      revisit   questions answered wrong this week, per module
    """
    tz_offset = _tz_offset()
    now = datetime.now(timezone.utc)
    today = local_day(now, tz_offset)
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    week_end = (
        datetime.combine(sunday + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        - timedelta(minutes=tz_offset)
    )
    monday_start = datetime.combine(monday, datetime.min.time(), tzinfo=timezone.utc) - timedelta(minutes=tz_offset)

    try:
        user_id = g.user_id
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_modules = pool.submit(_modules, user_id)
            f_events = pool.submit(events_between, user_id, now, week_end)
            f_weak = pool.submit(_weak_questions, user_id)
            modules, workspaces = f_modules.result()
            f_assess = pool.submit(_assessments, modules, workspaces)
            f_progress = pool.submit(_progress, user_id, modules, workspaces, today)
            events = f_events.result()
            weak = f_weak.result()
            assessments = f_assess.result()
            by_module = f_progress.result()
    except Exception:
        current_app.logger.exception("Could not build the week's to-dos for %s", g.user_id)
        return jsonify({"error": "Unable to load your notifications. Please try again."}), 502

    items: list[dict] = []
    for a in assessments:
        if a["due"] and today <= a["due"] <= sunday:
            items.append(
                {
                    "id": f"assessment:{a['assessment_id']}",
                    "kind": "deadline",
                    "title": f"{a['module_code']} {a['name']}",
                    "detail": ("date guessed from its teaching week; check it in Course info" if a["inferred"] else a["kind"]),
                    "module_id": a["module_id"],
                    "date": a["due"].isoformat(),
                    "inferred": a["inferred"],
                }
            )
    for e in events:
        starts = _parse_instant(e["starts_at"])
        planned = e.get("type") == "Revision" and PLAN_TAG in (e.get("description") or "")
        if not planned and e.get("type") not in DUE_EVENT_TYPES:
            continue
        # An assessment's own event is already listed above.
        if not planned and (e.get("assessment_id") or (e.get("all_day") and PLAN_TAG in (e.get("description") or ""))):
            continue
        items.append(
            {
                "id": f"event:{e['event_id']}" + (f"@{e['occurrence_start']}" if e.get("occurrence_start") else ""),
                "kind": "revision" if planned else "deadline",
                "title": e["title"],
                "detail": "revision block" if planned else e.get("type", "").lower(),
                "module_id": e.get("module_id"),
                "date": local_day(starts, tz_offset).isoformat(),
                "starts_at": e["starts_at"],
                "all_day": bool(e.get("all_day")),
            }
        )
    items.extend(study_todos(modules, by_module, sunday))
    missed: dict[str, int] = {}
    for q in weak:
        answered = q.get("answered_at")
        if answered and _parse_instant(answered) >= monday_start:
            missed[q["module_id"]] = missed.get(q["module_id"], 0) + 1
    for module_id, n in missed.items():
        code = modules.get(module_id, {}).get("module_code", "Module")
        items.append(
            {
                "id": f"revisit:{module_id}",
                "kind": "revisit",
                "title": f"{code}: {n} question{'' if n == 1 else 's'} to retry",
                "detail": "answered wrong this week",
                "module_id": module_id,
                "date": sunday.isoformat(),
            }
        )
    order = {"deadline": 0, "revision": 1, "quiz": 2, "catchup": 3, "revisit": 4}
    items.sort(key=lambda i: (i["date"], i.get("starts_at") or "", order[i["kind"]], i["title"]))
    return _no_store({"week_start": monday.isoformat(), "week_end": sunday.isoformat(), "items": items})
