"""Mentora AI (formerly Protege Mode): the student teaches, the AI learns.

The Mentora AI tab is one ongoing chat per module. The student does not pick
a topic: the app does (next_topic), this week's first, then the weeks their
quizzes say they are weak on, and a classmate opens each topic with a
question. Each topic is a protege_sessions row (a "segment"); the chat is the
module's segments in time order, so history needs no table of its own. Once a
topic has been taught well, or after MAX_TOPIC_TURNS answers, the segment is
closed (and counts towards mastery) and the next one is opened in the same
reply. Bringing weak earlier weeks back is what next_topic does across the
whole chat, so the once-per-session detour below (resurfacing) is no longer
started; a session already in one finishes it as before.

The charter's protege effect, and the inverse of /api/chat. There the AI
tutors the student; here the student explains a topic in their own words to
two agents (gemini.py):

  1. invigilator  marks the explanation against the module's materials and
                  says what is missing or wrong. Never shown verbatim, and
                  never given the chat settings, so scores mean the same
                  for everyone.
  2. classmates   1 to 3 AI classmates who have not studied the topic, each
                  with a name and personality from the student's settings
                  (protege_settings). One call writes all their replies; the
                  lead asks about the gaps the invigilator just found, and
                  the lead rotates so each gets a turn.

Three charter rules shape the routes below.

* **The gate delays, it does not block.** Evaluation Mode decides whether a
  student is ready to teach a topic. Below the bar they are offered a guided
  review and may re-attempt, so `locked` is advisory and a session can always
  be started.
* **Not just this week.** Topics are ranked weakest-first from `topic_mastery`,
  so a forgotten week 2 topic outranks a fresh week 7 one. This is what makes
  teach-back the spaced-repetition mechanism rather than a separate reminder.
* **Teaching counts as mastery.** A completed session's score feeds
  `topic_mastery` beside Evaluation attempts.
* **The AI student brings old topics back.** Once this week's topic has been
  taught well, the AI student asks about one earlier topic the student is
  weak on, like a classmate asking for week 3 again. That part is marked
  against the earlier topic and saved as its own completed teach-back, so it
  counts towards that week's mastery and never this one's. The student does
  not have to notice they are forgetting something; the agent surfaces it.

  GET    /api/protege/settings?module_id=  -> {settings, defaults, limits, catalogue}
  PATCH  /api/protege/settings         -> save a partial change to the chat settings
  DELETE /api/protege/settings?module_id=  -> reset them to the defaults
  GET    /api/protege/chats?module_id=   -> {chats}: the student's chats, newest first
  GET    /api/protege/chat?module_id=&chat_id=  -> {segments, summary, ended, settings, agents}: one chat
  POST   /api/protege/chat/next          -> close the current topic, open the next with a question
  POST   /api/protege/chat/members       -> classmates join or leave the live chat after a settings change
  POST   /api/protege/chat/end           -> end the chat: the classmates recap its key learning points
  DELETE /api/protege/chats/<chat_id>    -> hide a chat and wipe its text; its scores stay
  GET  /api/protege/topics?module_id=   -> {topics, active}
  POST /api/protege/session             -> start or resume a session
  POST /api/protege/turn                -> the student's explanation -> the classmates' replies
  POST /api/protege/end                 -> finish and record mastery

Schema: migrations/20260923000200_protege_sessions.sql and
20261024000000_protege_settings.sql. Spec: MENTORA_SETTINGS.md.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from uuid import uuid4

from flask import Blueprint, current_app, g, jsonify, request

import gemini
import ingest
import protege_catalogue as catalogue
import schedule
from auth import require_auth
from routes.evaluation import MASTERY_THRESHOLD, WEAK_THRESHOLD
from supabase_client import get_supabase_admin

bp = Blueprint("protege", __name__)

SESSION_COLUMNS = (
    "session_id, module_id, topic, teaching_week, transcript, understanding, "
    "gaps, inaccuracies, feedback, status, resurface, resurfaced_from, created_at, updated_at"
)

MAX_EXPLANATION_CHARS = 4000
MAX_CONTEXT_CHARS = 12_000
# Retrieval passages to put in front of the agents, per turn.
RETRIEVAL_K = 6
# The topic list stays short enough to pick from: a few topics a week, with
# rewordings of the same idea merged.
TOPICS_PER_WEEK = 3
DUPLICATE_RATIO = 0.8
# Resurfacing waits until the student has explained this week's topic for at
# least this many turns, and gives the earlier topic at most this many answers
# before handing the conversation back.
RESURFACE_AFTER_TURNS = 2
RESURFACE_MAX_TURNS = 3
# A topic in the chat is closed once taught well, or after this many answers.
MAX_TOPIC_TURNS = 6
# Topics of the last few segments are not asked again while others remain.
RECENT_TOPICS = 3
# How many earlier segments the history scan and one page of the chat cover.
HISTORY_SCAN = 40
# How many segments the chat list is built from: plenty for a semester.
CHATS_SCAN = 300
SCHOOL_TZ = timezone(timedelta(hours=8))


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


# -- chat settings ---------------------------------------------------------
#
# How the classmates talk, per student per module (protege_settings). Every
# control is a plain choice from protege_catalogue; nothing here reaches the
# invigilator, so scores mean the same whatever the student picks.

LIMITS = {"agents": (1, 3), "creativity": (0.0, 1.0), "turns_per_topic": (2, 10), "name_max": 20}
CLASSMATE_IDS = ("a1", "a2", "a3")
# Groups were capped at three after a4 had shipped; saved rows may still hold it.
RETIRED_IDS = ("a4",)
OLD_MAX_AGENTS = 4
CLASSMATE_FIELDS = ("name", "personality", "length", "challenge")
# The transcript calls the student these.
RESERVED_NAMES = {"student", "me", "you"}

# Reproduces the chat from before settings existed: one curious classmate,
# normal length and challenge, temperature 0.7, six answers a topic.
DEFAULT_SETTINGS = {
    "agents": 1,
    "creativity": 0.7,
    "turns_per_topic": MAX_TOPIC_TURNS,
    "classmates": [
        {"id": "a1", "name": "Mentora", "personality": "curious", "length": 2, "challenge": 2},
        {"id": "a2", "name": "Sam", "personality": "sceptic", "length": 2, "challenge": 2},
        {"id": "a3", "name": "Priya", "personality": "precise", "length": 2, "challenge": 2},
    ],
}


class SettingsError(ValueError):
    """An invalid setting. `field` names the control, e.g. classmates.a2.name."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def _whole(value, field: str, low: int, high: int, what: str) -> int:
    integral = isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if isinstance(value, bool) or not integral or not low <= value <= high:
        raise SettingsError(field, f"{what} must be a whole number from {low} to {high}.")
    return int(value)


def _choice(value, field: str, options: dict, what: str):
    # True == 1 in Python, so booleans are ruled out before the lookup.
    if isinstance(value, bool) or isinstance(value, float) or value not in options:
        raise SettingsError(field, f"Unknown {what}: {value!r}.")
    return value


def _name(value, field: str) -> str:
    if not isinstance(value, str):
        raise SettingsError(field, "A name must be text.")
    name = value.strip()
    if not 1 <= len(name) <= LIMITS["name_max"]:
        raise SettingsError(field, f"A name must be 1 to {LIMITS['name_max']} characters.")
    if not all(ch.isalnum() or ch in " '-" for ch in name):
        raise SettingsError(field, "A name can only use letters, digits, spaces, ' and -.")
    if name.lower() in RESERVED_NAMES:
        raise SettingsError(field, f"\"{name}\" is what the chat calls you. Pick another name.")
    return name


def merge_settings(current: dict, patch: dict) -> dict:
    """Apply a partial update to full settings and validate the result.
    Raises SettingsError(field, message) on anything invalid; unknown keys
    are errors too, so a frontend typo shows up instead of being ignored.

    patch may hold any of agents / creativity / turns_per_topic, and
    `classmates` as a list of PARTIAL entries matched by id, e.g.
    {"classmates": [{"id": "a2", "personality": "devil"}]}."""
    if not isinstance(patch, dict):
        raise SettingsError("settings", "settings must be an object.")
    merged = deepcopy(current)
    changed: set[str] = set()
    for key, value in patch.items():
        if key == "agents":
            merged["agents"] = _whole(value, "agents", *LIMITS["agents"], "Classmates")
        elif key == "turns_per_topic":
            merged["turns_per_topic"] = _whole(value, "turns_per_topic", *LIMITS["turns_per_topic"], "Answers per topic")
        elif key == "creativity":
            low, high = LIMITS["creativity"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise SettingsError("creativity", f"Creativity must be a number from {low:g} to {high:g}.")
            merged["creativity"] = round(float(value), 1)
        elif key == "classmates":
            changed = _merge_classmates(merged["classmates"], value)
        else:
            raise SettingsError(str(key), f"Unknown setting: {key}.")
    seen: dict[str, str] = {}
    # A clash is reported on the classmate the student just renamed.
    order = sorted(merged["classmates"], key=lambda c: c["id"] in changed)
    for c in order:
        key = c["name"].lower()
        if key in seen:
            raise SettingsError(f"classmates.{c['id']}.name", f"{seen[key]} already has that name.")
        seen[key] = c["name"]
    return merged


def _merge_classmates(classmates: list[dict], entries) -> set[str]:
    """Apply partial classmate entries in place; returns the ids changed."""
    if not isinstance(entries, list):
        raise SettingsError("classmates", "classmates must be a list.")
    by_id = {c["id"]: c for c in classmates}
    changed: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("id") not in by_id:
            got = entry.get("id") if isinstance(entry, dict) else entry
            raise SettingsError("classmates", f"Unknown classmate: {got!r}.")
        cid = entry["id"]
        target = by_id[cid]
        for key, value in entry.items():
            field = f"classmates.{cid}.{key}"
            if key == "id":
                continue
            if key == "name":
                target["name"] = _name(value, field)
            elif key == "personality":
                target["personality"] = _choice(value, field, catalogue.PERSONALITIES, "personality")
            elif key == "length":
                target["length"] = _choice(value, field, catalogue.LENGTHS, "length")
            elif key == "challenge":
                target["challenge"] = _choice(value, field, catalogue.CHALLENGES, "challenge level")
            else:
                raise SettingsError(field, f"Unknown classmate setting: {key}.")
        changed.add(cid)
    return changed


def _saved_settings(user_id: str, module_id: str) -> dict | None:
    rows = (
        get_supabase_admin()
        .table("protege_settings")
        .select("settings")
        .eq("user_id", user_id)
        .eq("module_id", module_id)
        .limit(1)
        .execute()
        .data
    )
    return rows[0].get("settings") or {} if rows else None


def _within_cap(saved: dict) -> dict:
    """A row saved when a group could have four classmates, read as three:
    a4 is dropped and agents: 4 becomes 3. A PATCH still rejects both."""
    if not isinstance(saved, dict):
        return saved
    saved = dict(saved)
    top = LIMITS["agents"][1]
    agents = saved.get("agents")
    if isinstance(agents, int) and not isinstance(agents, bool) and top < agents <= OLD_MAX_AGENTS:
        saved["agents"] = top
    if isinstance(saved.get("classmates"), list):
        saved["classmates"] = [c for c in saved["classmates"] if not (isinstance(c, dict) and c.get("id") in RETIRED_IDS)]
    return saved


def load_settings(user_id: str, module_id: str) -> dict:
    """The saved row merged over DEFAULT_SETTINGS (a row saved before a key
    existed still gets that key's default). A row that no longer validates
    falls back to the defaults and logs a warning; it never breaks the chat."""
    saved = _saved_settings(user_id, module_id)
    if saved is None:
        return deepcopy(DEFAULT_SETTINGS)
    try:
        return merge_settings(DEFAULT_SETTINGS, _within_cap(saved))
    except SettingsError as err:
        current_app.logger.warning(
            "Ignoring invalid Mentora settings for %s / %s (%s: %s)", user_id, module_id, err.field, err
        )
        return deepcopy(DEFAULT_SETTINGS)


def _chat_settings(user_id: str, module_id: str) -> dict:
    """load_settings for the chat itself: if the settings cannot be read at
    all (say the table is not there yet), the chat goes on with the defaults."""
    try:
        return load_settings(user_id, module_id)
    except Exception:  # noqa: BLE001
        current_app.logger.exception("Could not load Mentora settings for %s / %s", user_id, module_id)
        return deepcopy(DEFAULT_SETTINGS)


def active_classmates(settings: dict) -> list[dict]:
    return settings["classmates"][: settings["agents"]]


def lead_of(classmates: list[dict], count: int) -> dict:
    """Who asks the main question. In a turn `count` is the student's answers
    on the topic; when a topic opens, the topics before it in the chat. Each
    classmate gets their turn."""
    return classmates[count % len(classmates)]


def _agents(settings: dict) -> list[dict]:
    return [{"id": c["id"], "name": c["name"], "personality": c["personality"]} for c in active_classmates(settings)]


def _settings_payload(settings: dict) -> dict:
    return {
        "settings": settings,
        "defaults": deepcopy(DEFAULT_SETTINGS),
        "limits": {key: list(v) if isinstance(v, tuple) else v for key, v in LIMITS.items()},
        "catalogue": catalogue.public_catalogue(),
    }


def _said(classmate: dict, content: str) -> dict:
    """A classmate's transcript entry. `name` is a snapshot: renaming them
    later does not rewrite what they said."""
    return {"role": "assistant", "content": content, "agent": classmate["id"], "name": classmate["name"]}


# -- topics ----------------------------------------------------------------


def _mastery_by_week(user_id: str, module_id: str) -> dict:
    """{teaching_week or None: mastery} for one module, both modes combined."""
    rows = (
        get_supabase_admin()
        .table("topic_mastery")
        .select("teaching_week, mastery")
        .eq("user_id", user_id)
        .eq("module_id", module_id)
        .execute()
        .data
    )
    return {r["teaching_week"]: float(r["mastery"] or 0) for r in rows}


def _assessments_ahead(module_id: str) -> list[dict]:
    """The module's assessments still to come, earliest first. One with no
    week and no date (typically the final) sorts last and covers every week."""
    from datetime import date

    rows = (
        get_supabase_admin()
        .table("assessments")
        .select("name, kind, teaching_week, due_date, weight_percent")
        .eq("module_id", module_id)
        .execute()
        .data
    )
    today = date.today().isoformat()
    ahead = [r for r in rows if (r.get("due_date") or "9999") >= today]
    ahead.sort(key=lambda r: (r.get("teaching_week") or 99, r.get("due_date") or "9999"))
    return ahead


def _examined_in(week: int | None, ahead: list[dict]) -> dict | None:
    """The first upcoming assessment whose week reaches this topic's week."""
    if week is None:
        return None
    for item in ahead:
        cutoff = item.get("teaching_week")
        if cutoff is None or week <= cutoff:
            return item
    return None


def _topics(user_id: str, module_id: str) -> list[dict]:
    """What this student could teach, weakest first.

    Topics come from the module's uploads (module_contents.topics, written when
    a deck is synthesised) and fall back to its learning outcomes, so a
    classroom with an outline but no deck still offers something to teach.
    """
    supabase = get_supabase_admin()
    contents = (
        supabase.table("module_contents")
        .select("content_id, topics, topic_weeks, week_number, created_at")
        .eq("module_id", module_id)
        # An outline is the plan, not teachable material.
        .neq("content_type", "course_outline")
        .order("created_at", desc=True)
        .execute()
        .data
    )
    by_week = _mastery_by_week(user_id, module_id)
    seen: set[str] = set()
    topics: list[dict] = []
    per_week: dict[int | None, int] = {}
    for content in contents:
        topic_weeks = content.get("topic_weeks") or []
        for i, name in enumerate(content.get("topics") or []):
            key = name.strip().lower()
            # Re-synthesising a deck rewords the same ideas; near-duplicates
            # are one topic, not five.
            if not key or key in seen or _near_duplicate(key, seen):
                continue
            seen.add(key)
            # The topic's own week (tagged against the plan when the deck was
            # built) beats the upload's, which for a multi-week set is only
            # its first week.
            tagged = topic_weeks[i] if i < len(topic_weeks) else None
            week = tagged if isinstance(tagged, int) and 1 <= tagged <= 13 else content.get("week_number")
            # Newest uploads come first, so the cap keeps the latest wording.
            if per_week.get(week, 0) >= TOPICS_PER_WEEK:
                continue
            per_week[week] = per_week.get(week, 0) + 1
            # An unseen topic has no score; treat it as ready to teach only
            # once it has been evaluated, per the charter's gate.
            score = by_week.get(week)
            topics.append(
                {
                    "topic": name.strip(),
                    "teaching_week": week,
                    "mastery": score,
                    "locked": score is None or score < MASTERY_THRESHOLD,
                    "reason": _gate_reason(score),
                }
            )
    if not topics:
        outcomes = (
            supabase.table("learning_outcomes")
            .select("outcome_text, teaching_week, position")
            .eq("module_id", module_id)
            .order("position")
            .execute()
            .data
        )
        for outcome in outcomes:
            name = (outcome.get("outcome_text") or "").strip()
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            week = outcome.get("teaching_week")
            score = by_week.get(week)
            topics.append(
                {
                    "topic": name,
                    "teaching_week": week,
                    "mastery": score,
                    "locked": score is None or score < MASTERY_THRESHOLD,
                    "reason": _gate_reason(score),
                }
            )
    # Topics the next assessment covers (its week and before) carry its name,
    # and among ready topics they come first; within that, weakest first, and
    # never-attempted last: you cannot teach what you have not been evaluated
    # on yet.
    ahead = _assessments_ahead(module_id)
    order = {a["name"]: i for i, a in enumerate(ahead)}
    for t in topics:
        examined = _examined_in(t["teaching_week"], ahead)
        t["assessment"] = examined["name"] if examined else None
        t["assessment_week"] = examined.get("teaching_week") if examined else None
    topics.sort(
        key=lambda t: (
            order.get(t["assessment"], len(order)),
            t["teaching_week"] or 99,
            t["mastery"] is None,
            t["mastery"] if t["mastery"] is not None else 1.0,
        )
    )
    return topics


def _near_duplicate(key: str, seen: set[str]) -> bool:
    return any(SequenceMatcher(None, key, other).ratio() >= DUPLICATE_RATIO for other in seen)


def _gate_reason(score: float | None) -> str:
    if score is None:
        return "Take the quiz on this topic first, then you can teach it."
    if score < WEAK_THRESHOLD:
        return "Review this topic and re-take the quiz to unlock teaching it."
    if score < MASTERY_THRESHOLD:
        return "Almost there. One more good quiz run unlocks teaching it."
    return "Ready to teach."


# -- session helpers -------------------------------------------------------


def _active_session(user_id: str, module_id: str) -> dict | None:
    rows = (
        get_supabase_admin()
        .table("protege_sessions")
        .select(SESSION_COLUMNS)
        .eq("user_id", user_id)
        .eq("module_id", module_id)
        .eq("status", "active")
        .limit(1)
        .execute()
        .data
    )
    return rows[0] if rows else None


def _owned_session(user_id: str, session_id: str) -> dict | None:
    rows = (
        get_supabase_admin()
        .table("protege_sessions")
        .select(SESSION_COLUMNS)
        .eq("session_id", session_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
    )
    return rows[0] if rows else None


def _materials(user_id: str, module_id: str, query: str) -> str:
    """The passages of the module closest to what is being taught.

    Both agents need the source of truth: the invigilator to mark against it,
    the AI student to avoid inventing facts. Retrieval failure is not fatal -
    the session still runs, just less grounded.
    """
    try:
        hits = ingest.relevant_passages(user_id, module_id, query, RETRIEVAL_K)
    except Exception:  # noqa: BLE001
        current_app.logger.exception("Protege retrieval failed for module %s", module_id)
        return ""
    return "\n\n".join(h["text"] for h in hits)[:MAX_CONTEXT_CHARS]


def _shape(session: dict) -> dict:
    return {
        "session_id": session["session_id"],
        "module_id": session["module_id"],
        "topic": session["topic"],
        "teaching_week": session.get("teaching_week"),
        "transcript": session.get("transcript") or [],
        "understanding": float(session["understanding"]) if session.get("understanding") is not None else None,
        "gaps": session.get("gaps") or [],
        "inaccuracies": session.get("inaccuracies") or [],
        "feedback": session.get("feedback"),
        "status": session["status"],
        # The earlier topic the AI student brought back, once it has.
        "resurface": _resurface_shape(session.get("resurface")),
        # Why the app chose this topic, shown above it in the chat.
        "why": _why(session.get("transcript") or []),
        "chat_id": _chat_id(session),
        "created_at": session.get("created_at"),
    }


def _chat_id(session: dict) -> str:
    """Which chat a topic belongs to: the first topic of a chat names it, and
    the rest carry its id on their opening question. Topics from before chats
    existed stand alone."""
    transcript = session.get("transcript") or []
    opening = transcript[0] if transcript and isinstance(transcript[0], dict) else {}
    return (opening.get("opening") or {}).get("chat_id") or session["session_id"]


def _opening(session: dict) -> dict:
    transcript = session.get("transcript") or []
    first = transcript[0] if transcript and isinstance(transcript[0], dict) else {}
    return first.get("opening") or {}


def _deleted(session: dict) -> bool:
    return bool(_opening(session).get("deleted"))


def chat_list(segments: list[dict]) -> list[dict]:
    """Segments (newest first) -> the chats they make up, newest first, each
    {chat_id, title, topics, started_at, updated_at, active}. Deleted chats
    are left out."""
    chats: dict[str, list[dict]] = {}
    for s in segments:
        if not _deleted(s):
            chats.setdefault(_chat_id(s), []).append(s)
    out = []
    for chat_id, rows in chats.items():
        rows = sorted(rows, key=lambda r: r.get("created_at") or "")
        first = rows[0]
        title = f"Week {first['teaching_week']} · {first['topic']}" if first.get("teaching_week") else first["topic"]
        if len(rows) > 1:
            title += f" and {len(rows) - 1} more"
        out.append(
            {
                "chat_id": chat_id,
                "title": title,
                "topics": len(rows),
                "started_at": first.get("created_at"),
                "updated_at": max(r.get("updated_at") or r.get("created_at") or "" for r in rows),
                "active": any(r.get("status") == "active" for r in rows),
            }
        )
    out.sort(key=lambda c: c["updated_at"] or "", reverse=True)
    return out


def _why(transcript: list[dict]) -> str | None:
    opening = transcript[0] if transcript else {}
    return (opening.get("opening") or {}).get("why") if isinstance(opening, dict) else None


# -- the chat: which topic next --------------------------------------------


def _quiz_by_week(user_id: str, module_id: str) -> dict[int, float]:
    """{teaching_week: quiz score 0-1} for the weeks the student has quizzed,
    from the latest answer to each multiple-choice question (user_week_quiz,
    the same score the Progress tab shows)."""
    rows = (
        get_supabase_admin()
        .table("user_week_quiz")
        .select("teaching_week, attempted, score")
        .eq("user_id", user_id)
        .eq("module_id", module_id)
        .execute()
        .data
    )
    return {
        r["teaching_week"]: float(r["score"])
        for r in rows
        if r.get("teaching_week") and r.get("attempted") and r.get("score") is not None
    }


def _current_week(module: dict) -> int | None:
    """The teaching week today: from the school's academic calendar once an
    admin has entered it, else counted from the workspace's "Week 1 starts".
    In recess it is the week just finished; null before term or with neither."""
    from routes import schedule as schedule_routes  # the calendar loaders live there

    today = datetime.now(SCHOOL_TZ).date()
    rows = (
        get_supabase_admin()
        .table("workspaces")
        .select("start_date")
        .eq("workspace_id", module.get("workspace_id"))
        .limit(1)
        .execute()
        .data
    )
    start = schedule_routes._parse_date(rows[0].get("start_date")) if rows else None
    semesters = schedule_routes._academic_semesters()
    if semesters:
        weeks = schedule_routes._semester_weeks(semesters, start)
        started = [
            w["teaching_week"]
            for w in weeks
            if w.get("week_type") == "teaching" and w.get("teaching_week") and w.get("start_date") and w["start_date"] <= today
        ]
        if started:
            return max(started)
    return schedule.teaching_week_on(start, today) or schedule.teaching_weeks_before(start, today) or None


def next_topic(
    topics: list[dict], current_week: int | None, quiz: dict[int, float], history: list[dict]
) -> dict | None:
    """The topic the AI student asks about next, as {topic, teaching_week, why}.

    topics is _topics(); quiz is _quiz_by_week(); history is the module's
    recent segments, newest first ({topic, understanding, status}). In order:
      1. this week's topics,
      2. earlier weeks the student's quiz says they are weak on, weakest first,
      3. earlier weeks not quizzed yet, earliest first,
      4. refreshers: topics already taught well, or weeks passed,
      then topics with no week, then weeks still to come.
    Within a rank the topic asked least recently goes first, and the last few
    topics are skipped while anything else is left. With no current week
    known, every week counts as earlier.
    """
    if not topics:
        return None
    key = lambda name: name.strip().lower()  # noqa: E731
    recent = {key(h["topic"]) for h in history[:RECENT_TOPICS]}
    taught_well = {
        key(h["topic"])
        for h in history
        if h.get("status") == "complete" and float(h.get("understanding") or 0) >= MASTERY_THRESHOLD
    }
    last_asked: dict[str, int] = {}
    for i, h in enumerate(history):
        last_asked.setdefault(key(h["topic"]), i)

    def rank(t: dict) -> tuple:
        week = t.get("teaching_week")
        score = quiz.get(week) if week else None
        if week is None:
            tier, sub, why = 4, 0.0, "From your notes"
        elif current_week is not None and week > current_week:
            tier, sub, why = 5, float(week), f"Coming up in Week {week}"
        elif week == current_week:
            tier, sub, why = 0, 0.0, "This week's topic"
        elif score is not None and score < MASTERY_THRESHOLD:
            tier, sub, why = 1, score, f"Your Week {week} quiz: {round(score * 100)}%"
        elif score is None:
            tier, sub, why = 2, float(week), f"Week {week}: not quizzed yet"
        else:
            tier, sub, why = 3, 0.0, f"A refresher on Week {week}"
        if key(t["topic"]) in taught_well and tier < 3:
            tier, sub, why = 3, 0.0, f"A refresher on Week {week}" if week else "A refresher"
        never = len(history) + 1
        return (tier, sub, -last_asked.get(key(t["topic"]), never), week or 99), why

    pool = [t for t in topics if key(t["topic"]) not in recent] or topics
    best = min(pool, key=lambda t: rank(t)[0])
    return {"topic": best["topic"], "teaching_week": best.get("teaching_week"), "why": rank(best)[1]}


def _chat_topics(user_id: str, module_id: str) -> list[dict]:
    """What the AI student can ask about: _topics(), plus the weekly plan's
    lecture topic for every week the uploads have not named a topic for, so
    this week (and every week with a quiz) has something even before its
    notes are uploaded or their deck is written."""
    topics = _topics(user_id, module_id)
    covered = {t.get("teaching_week") for t in topics}
    weeks = (
        get_supabase_admin()
        .table("module_weeks")
        .select("teaching_week, lecture_topic")
        .eq("module_id", module_id)
        .execute()
        .data
    )
    for w in weeks:
        name = " ".join((w.get("lecture_topic") or "").split())
        if name and w.get("teaching_week") not in covered:
            topics.append({"topic": name[:200], "teaching_week": w["teaching_week"], "mastery": None})
    return topics


def _history(user_id: str, module_id: str, limit: int = HISTORY_SCAN) -> list[dict]:
    """The module's chat segments, newest first. A detour saved as its own
    teach-back (resurfaced_from) is already inside its parent's transcript."""
    query = (
        get_supabase_admin()
        .table("protege_sessions")
        .select(SESSION_COLUMNS)
        .eq("user_id", user_id)
        .eq("module_id", module_id)
        .is_("resurfaced_from", "null")
    )
    return query.order("created_at", desc=True).limit(limit).execute().data


class NothingToAsk(Exception):
    """The module has no topics yet: no notes uploaded, no outcomes."""


def _close_segment(session: dict, scored: bool) -> dict:
    """End a topic: complete (counting towards mastery) when it was answered
    and scored, abandoned otherwise, so skipping cannot lower mastery."""
    status = "complete" if scored and session.get("understanding") is not None else "abandoned"
    return (
        get_supabase_admin()
        .table("protege_sessions")
        .update({"status": status})
        .eq("session_id", session["session_id"])
        .execute()
        .data[0]
    )


def _open_segment(
    user_id: str,
    module: dict,
    previous_topic: str | None = None,
    chat_id: str | None = None,
    settings: dict | None = None,
) -> dict:
    """Pick the next topic and open it with a classmate's question, in chat
    `chat_id`, or as the first topic of a new chat when it is None. Which
    topic is shared across chats: they are rooms of one history.

    The classmates take turns opening topics. On a new chat with more than
    one, the others say hello after the question."""
    module_id = module["module_id"]
    settings = settings or _chat_settings(user_id, module_id)
    topics = _chat_topics(user_id, module_id)
    if not topics:
        raise NothingToAsk
    history = _history(user_id, module_id)
    pick = next_topic(topics, _current_week(module), _quiz_by_week(user_id, module_id), history)
    materials = _materials(user_id, module_id, pick["topic"])
    classmates = active_classmates(settings)
    before = sum(1 for h in history if _chat_id(h) == chat_id) if chat_id else 0
    lead = lead_of(classmates, before)
    others = [c for c in classmates if c is not lead] if chat_id is None else []
    said = gemini.protege_open_question(
        pick["topic"], pick["teaching_week"], materials, previous_topic, lead, others, settings["creativity"]
    )
    messages = [{"agent": lead["id"], "name": lead["name"], "content": said}] if isinstance(said, str) else said
    by_id = {c["id"]: c for c in classmates}
    # The id is made here so a new chat's first topic can name the chat.
    session_id = str(uuid4())
    meta = {"why": pick["why"], "chat_id": chat_id or session_id}
    if chat_id is None:
        # Who is in the chat, for /chat/members; the hellos below are their joins.
        meta["members"] = [c["id"] for c in classmates]
    opening = {**_said(lead, messages[0]["content"]), "opening": meta}
    hellos = [_said(by_id[m["agent"]], m["content"]) for m in messages[1:]]
    row = {
        "session_id": session_id,
        "user_id": user_id,
        "module_id": module_id,
        "topic": pick["topic"][:200],
        "teaching_week": pick["teaching_week"],
        "transcript": [opening, *hellos],
        "status": "active",
    }
    return get_supabase_admin().table("protege_sessions").insert(row).execute().data[0]


# -- the chat: ending, recap, deleting -------------------------------------

NOTHING_EXPLAINED = "Nothing was explained in this chat, so there is nothing to recap."


def _chat_rows(user_id: str, module_id: str, chat_id: str) -> list[dict]:
    """One chat's topics, oldest first."""
    rows = [r for r in _history(user_id, module_id, CHATS_SCAN) if _chat_id(r) == chat_id]
    return sorted(rows, key=lambda r: r.get("created_at") or "")


def _summarise(user_id: str, module_id: str, rows: list[dict], classmates: list[dict] | None = None) -> dict:
    """The classmates' recap of a finished chat: {intro, topics, revisit},
    each topic {topic, teaching_week, understanding, status, points}. Topics
    that were never answered are listed without points; with none answered
    at all there is nothing for the AI to recap."""
    answered = [
        r for r in rows if r.get("understanding") is not None and any(m.get("role") == "user" for m in r.get("transcript") or [])
    ]
    points: dict[str, list[str]] = {}
    intro, revisit = NOTHING_EXPLAINED, []
    if answered:
        recap = gemini.protege_chat_summary(
            [
                {
                    "topic": r["topic"],
                    "week": r.get("teaching_week"),
                    "understanding": r.get("understanding"),
                    "gaps": r.get("gaps") or [],
                    "inaccuracies": r.get("inaccuracies") or [],
                    "transcript": r.get("transcript") or [],
                }
                for r in answered
            ],
            _materials(user_id, module_id, "\n".join(r["topic"] for r in answered)),
            classmates=classmates,
        )
        intro, revisit = recap.get("intro") or "", recap.get("revisit") or []
        for i, t in enumerate(recap.get("topics") or []):
            # Matched by name, falling back on order: the model may reword it.
            name = next((r["topic"] for r in answered if r["topic"].strip().lower() == t["topic"].strip().lower()), None)
            name = name or (answered[i]["topic"] if i < len(answered) else t["topic"])
            points.setdefault(name, []).extend(t.get("points") or [])
    return {
        "intro": intro,
        "topics": [
            {
                "topic": r["topic"],
                "teaching_week": r.get("teaching_week"),
                "understanding": float(r["understanding"]) if r.get("understanding") is not None else None,
                "status": r["status"],
                "points": points.get(r["topic"], []),
            }
            for r in rows
        ],
        "revisit": revisit,
    }


def _store_summary(first: dict, summary: dict) -> None:
    """The recap lives on the chat's first topic, beside its chat id."""
    transcript = list(first.get("transcript") or [])
    if not transcript:
        return
    transcript[0] = {**transcript[0], "opening": {**_opening(first), "summary": summary}}
    get_supabase_admin().table("protege_sessions").update({"transcript": transcript}).eq(
        "session_id", first["session_id"]
    ).execute()


# -- resurfacing -----------------------------------------------------------


def ready_to_resurface(user_turns: int, verdict: dict, resurface: dict | None) -> bool:
    """Bring an earlier topic back once per session, and only when this week's
    topic is going well: switching while the student is struggling would leave
    them stuck on both."""
    if resurface or user_turns < RESURFACE_AFTER_TURNS:
        return False
    if verdict.get("complete"):
        return True
    return (
        float(verdict.get("understanding") or 0) >= MASTERY_THRESHOLD
        and not verdict.get("gaps")
        and bool(verdict.get("accurate"))
    )


def pick_resurface_topic(topics: list[dict], current_topic: str, current_week: int | None) -> dict | None:
    """The earlier topic to bring back, from _topics(): one from an earlier
    week (any other week when this one's is unknown) below the mastery bar.
    Weakest scored first, then never practised: a 45% week 3 matters more
    than a week 2 the student has not been quizzed on yet."""
    current = current_topic.strip().lower()
    pool = [
        t
        for t in topics
        if t.get("teaching_week") is not None
        and t["topic"].strip().lower() != current
        and (current_week is None or t["teaching_week"] < current_week)
        and (t.get("mastery") is None or t["mastery"] < MASTERY_THRESHOLD)
    ]
    pool.sort(
        key=lambda t: (
            t.get("mastery") is None,
            t["mastery"] if t.get("mastery") is not None else 0.0,
            t["teaching_week"],
        )
    )
    return pool[0] if pool else None


def own_turns(transcript: list[dict], resurface: dict | None, events: bool = False) -> list[dict]:
    """The transcript without the earlier-topic detour, for marking the
    session's own topic: explaining diffusion is not explaining CVD.
    Classmates joining or leaving are not teaching either, so their lines
    are left out too unless `events` (the classmates' own call sees them)."""
    turns = transcript
    if resurface:
        start = resurface.get("start", len(transcript))
        end = resurface.get("end", len(transcript))
        turns = transcript[:start] + transcript[end:]
    return turns if events else [m for m in turns if not m.get("event")]


def _save_resurfaced(session: dict, resurface: dict, turns: list[dict]) -> str | None:
    """File the detour as a completed teach-back of the earlier topic, so
    topic_mastery counts it for that week. Nothing is saved when the student
    never answered it, so being asked cannot lower their mastery."""
    if resurface.get("understanding") is None:
        return None
    row = {
        "user_id": g.user_id,
        "module_id": session["module_id"],
        "topic": resurface["topic"],
        "teaching_week": resurface.get("teaching_week"),
        "transcript": turns,
        "understanding": resurface["understanding"],
        "gaps": resurface.get("gaps") or [],
        "inaccuracies": resurface.get("inaccuracies") or [],
        "feedback": resurface.get("feedback"),
        "status": "complete",
        "resurfaced_from": session["session_id"],
    }
    try:
        return get_supabase_admin().table("protege_sessions").insert(row).execute().data[0]["session_id"]
    except Exception:  # noqa: BLE001 - the conversation must not fail on this
        current_app.logger.exception("Could not save the resurfaced topic for %s", session["session_id"])
        return None


def _resurface_shape(resurface: dict | None) -> dict | None:
    if not resurface:
        return None
    return {
        k: resurface.get(k)
        for k in ("topic", "teaching_week", "mastery_before", "status", "understanding", "turns", "feedback")
    }


# -- routes ----------------------------------------------------------------


@bp.get("/api/protege/settings")
@require_auth
def get_settings():
    """?module_id= -> {settings, defaults, limits, catalogue}: the Chat
    settings overlay. A student who has saved nothing gets the defaults."""
    module_id = (request.args.get("module_id") or "").strip()
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        settings = load_settings(g.user_id, module_id)
    except Exception:
        current_app.logger.exception("Could not load Mentora settings for %s", module_id)
        return _error("Unable to load your chat settings. Please try again.", 502)
    return _no_store(_settings_payload(settings))


@bp.patch("/api/protege/settings")
@require_auth
def patch_settings():
    """{module_id, settings: <partial>} -> the GET shape. Sent once per
    control change, so it stays cheap: one read, one upsert, no AI. Applies
    from the classmates' next message."""
    body = request.get_json(silent=True) or {}
    module_id = str(body.get("module_id") or "").strip()
    if not module_id or "settings" not in body:
        return _error("module_id and settings are required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        current = load_settings(g.user_id, module_id)
    except Exception:
        current_app.logger.exception("Could not load Mentora settings for %s", module_id)
        return _error("Unable to save your chat settings. Please try again.", 502)
    try:
        merged = merge_settings(current, body["settings"])
    except SettingsError as err:
        return jsonify({"error": str(err), "field": err.field}), 400
    row = {
        "user_id": g.user_id,
        "module_id": module_id,
        "settings": merged,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        get_supabase_admin().table("protege_settings").upsert(row, on_conflict="user_id,module_id").execute()
    except Exception:
        current_app.logger.exception("Could not save Mentora settings for %s", module_id)
        return _error("Unable to save your chat settings. Please try again.", 502)
    return _no_store(_settings_payload(merged))


@bp.delete("/api/protege/settings")
@require_auth
def reset_settings():
    """?module_id= -> the GET shape with the defaults: Reset to defaults."""
    module_id = (request.args.get("module_id") or "").strip()
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        get_supabase_admin().table("protege_settings").delete().eq("user_id", g.user_id).eq(
            "module_id", module_id
        ).execute()
    except Exception:
        current_app.logger.exception("Could not reset Mentora settings for %s", module_id)
        return _error("Unable to reset your chat settings. Please try again.", 502)
    return _no_store(_settings_payload(deepcopy(DEFAULT_SETTINGS)))


@bp.get("/api/protege/chats")
@require_auth
def chats():
    """?module_id= -> {chats}: the student's Mentora AI chats, newest first."""
    module_id = (request.args.get("module_id") or "").strip()
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        rows = _history(g.user_id, module_id, CHATS_SCAN)
    except Exception:
        current_app.logger.exception("Could not list the protege chats for %s", module_id)
        return _error("Unable to load your chats. Please try again.", 502)
    return _no_store({"chats": chat_list(rows)})


@bp.get("/api/protege/chat")
@require_auth
def chat():
    """?module_id=&chat_id= -> {segments}: one chat's topics, oldest first.
    Without chat_id, the chat with a question waiting, else the latest."""
    module_id = (request.args.get("module_id") or "").strip()
    chat_id = (request.args.get("chat_id") or "").strip() or None
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        rows = _history(g.user_id, module_id, CHATS_SCAN)
    except Exception:
        current_app.logger.exception("Could not load the protege chat for %s", module_id)
        return _error("Unable to load the chat. Please try again.", 502)
    settings = _chat_settings(g.user_id, module_id)
    rows = [r for r in rows if not _deleted(r)]
    if chat_id is None and rows:
        active = next((r for r in rows if r.get("status") == "active"), None)
        chat_id = _chat_id(active or rows[0])
    mine = sorted((r for r in rows if _chat_id(r) == chat_id), key=lambda r: r.get("created_at") or "")
    ended = bool(mine) and not any(r.get("status") == "active" for r in mine)
    summary = _opening(mine[0]).get("summary") if mine else None
    if ended and summary is None:
        # A chat ended by starting a new one, or from before recaps: make
        # its recap the first time it is opened.
        try:
            summary = _summarise(g.user_id, module_id, mine, active_classmates(settings))
            _store_summary(mine[0], summary)
        except Exception as err:  # noqa: BLE001 - the chat still opens without one
            current_app.logger.warning("Could not recap protege chat %s: %s", chat_id, err)
    return _no_store(
        {
            "chat_id": chat_id,
            "segments": [_shape(r) for r in mine],
            "summary": summary,
            "ended": ended,
            # Who is in the chat, for the header, without a second request.
            "settings": settings,
            "agents": _agents(settings),
        }
    )


@bp.post("/api/protege/chat/next")
@require_auth
def chat_next():
    """{module_id, skip?, new?} -> {session}: close the topic being taught and
    open the next with a classmate's question: in a new chat when `new` or
    when no question is waiting, else in the chat of the one being taught.
    A chat that has ended is not carried on. `skip` ("ask me something else")
    closes the current topic without a score."""
    body = request.get_json(silent=True) or {}
    module_id = str(body.get("module_id") or "").strip()
    skip = bool(body.get("skip"))
    new_chat = bool(body.get("new"))
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        module = ingest.user_module(g.user_id, module_id)
        if module is None:
            return _error("That module is not yours.", 404)
        active = _active_session(g.user_id, module_id)
        if active:
            _close_segment(active, scored=not skip)
        chat_id = None if new_chat or not active else _chat_id(active)
        # "Thanks for explaining" only follows a topic just taught in this chat.
        bridge = active["topic"] if active and not skip and chat_id and _chat_id(active) == chat_id else None
        session = _open_segment(g.user_id, module, bridge, chat_id, _chat_settings(g.user_id, module_id))
    except NothingToAsk:
        return _error("Upload your lecture notes first, so there is something to ask you about.", 409)
    except gemini.GeminiNotConfigured:
        return _error("AI is not configured on the server (GEMINI_API_KEY).", 503)
    except gemini.GeminiError as err:
        return _error(str(err), err.status)
    except Exception:
        current_app.logger.exception("Could not open the next protege topic for %s", module_id)
        return _error("Unable to start the next topic. Please try again.", 502)
    return _no_store({"session": _shape(session)}), 201


def _members(first: dict) -> list[str]:
    """Who is in a chat, from its first topic. A chat from before members
    were kept had one classmate."""
    return list(_opening(first).get("members") or ["a1"])


def _member_entries(joining: list[dict], leaving: list[dict], topic: str, creativity: float) -> list[dict]:
    """The join and leave lines for the transcript, leaves first. The AI
    writes them when it can; the catalogue's lines stand in when it cannot,
    so this never fails."""
    try:
        lines = gemini.protege_member_lines(joining, leaving, topic, creativity)
    except Exception as err:  # noqa: BLE001 - the change still shows, in plainer words
        current_app.logger.warning("Could not write classmate join/leave lines: %s", err)
        lines = {}
    entries = [{**_said(c, lines.get(c["id"]) or catalogue.LEAVE_FALLBACK), "event": "leave"} for c in leaving]
    for c in joining:
        fallback = catalogue.JOIN_FALLBACK.format(name=c["name"], intro=catalogue.PERSONALITIES[c["personality"]]["intro"])
        entries.append({**_said(c, lines.get(c["id"]) or fallback), "event": "join"})
    return entries


@bp.post("/api/protege/chat/members")
@require_auth
def chat_members():
    """{module_id} -> {session, joined, left}: after the settings overlay
    closes, show classmates joining or leaving the live chat.

    The change is worked out here, from the chat's stored members against
    the current settings, so calling twice (or after a lost request) never
    adds the same join twice. Leaves go first, then joins, on the live
    topic's transcript; joined and left are classmate ids."""
    body = request.get_json(silent=True) or {}
    module_id = str(body.get("module_id") or "").strip()
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        live = _active_session(g.user_id, module_id)
        if live is None:
            return _error("There is no chat going on.", 409)
        # Not _chat_settings: falling back to the defaults here would read
        # as everyone but Mentora leaving.
        settings = load_settings(g.user_id, module_id)
        rows = _chat_rows(g.user_id, module_id, _chat_id(live))
    except Exception:
        current_app.logger.exception("Could not load the protege chat members for %s", module_id)
        return _error("Unable to update the chat. Please try again.", 502)
    first = rows[0] if rows else live
    members = _members(first)
    current = active_classmates(settings)
    ids = [c["id"] for c in current]
    left = [m for m in members if m not in ids]
    joining = [c for c in current if c["id"] not in members]
    if not left and not joining:
        return _no_store({"session": _shape(live), "joined": [], "left": []})
    by_id = {c["id"]: c for c in settings["classmates"]}
    leaving = [by_id[m] for m in left if m in by_id]
    entries = _member_entries(joining, leaving, live["topic"], settings["creativity"])

    supabase = get_supabase_admin()
    transcript = list(live.get("transcript") or []) + entries
    try:
        if first["session_id"] == live["session_id"]:
            if transcript:
                transcript[0] = {**transcript[0], "opening": {**_opening(live), "members": ids}}
        elif first.get("transcript"):
            # Members first: if saving the lines then fails, a retry finds
            # no change rather than adding them twice.
            head = list(first["transcript"])
            head[0] = {**head[0], "opening": {**_opening(first), "members": ids}}
            supabase.table("protege_sessions").update({"transcript": head}).eq("session_id", first["session_id"]).execute()
        updated = (
            supabase.table("protege_sessions")
            .update({"transcript": transcript})
            .eq("session_id", live["session_id"])
            .execute()
            .data[0]
        )
    except Exception:
        current_app.logger.exception("Could not save the protege chat members for %s", module_id)
        return _error("Unable to update the chat. Please try again.", 502)
    return _no_store({"session": _shape(updated), "joined": [c["id"] for c in joining], "left": left})


@bp.post("/api/protege/chat/end")
@require_auth
def chat_end():
    """{module_id} -> {chat_id, summary}: end the chat with a question
    waiting. Its topic is closed (scored if answered) and the classmates
    recap the key learning points of the whole chat."""
    body = request.get_json(silent=True) or {}
    module_id = str(body.get("module_id") or "").strip()
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        active = _active_session(g.user_id, module_id)
        if active is None:
            return _error("There is no chat going on to end.", 409)
        _close_segment(active, scored=True)
        chat_id = _chat_id(active)
        rows = _chat_rows(g.user_id, module_id, chat_id)
        classmates = active_classmates(_chat_settings(g.user_id, module_id))
        summary = _summarise(g.user_id, module_id, rows, classmates)
        _store_summary(rows[0], summary)
    except gemini.GeminiNotConfigured:
        return _error("AI is not configured on the server (GEMINI_API_KEY).", 503)
    except gemini.GeminiError as err:
        # The chat has ended either way; its recap is made when it is next opened.
        return _error(f"The chat has ended, but the recap could not be written: {err}", err.status)
    except Exception:
        current_app.logger.exception("Could not end the protege chat for %s", module_id)
        return _error("Unable to end the chat. Please try again.", 502)
    return _no_store({"chat_id": chat_id, "summary": summary})


@bp.delete("/api/protege/chats/<chat_id>")
@require_auth
def delete_chat(chat_id: str):
    """?module_id= -> {deleted}: take a chat out of the list and wipe what
    was said in it. The rows and their scores stay, so the weeks' mastery
    does not change; only the text goes."""
    module_id = (request.args.get("module_id") or "").strip()
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        rows = [r for r in _chat_rows(g.user_id, module_id, chat_id) if not _deleted(r)]
        if not rows:
            return _error("That chat was not found.", 404)
        supabase = get_supabase_admin()
        marker = [{"role": "assistant", "content": "", "opening": {"chat_id": chat_id, "deleted": True}}]
        for row in rows:
            patch: dict = {"transcript": marker, "gaps": [], "inaccuracies": [], "feedback": None, "resurface": None}
            if row.get("status") == "active":
                patch["status"] = "complete" if row.get("understanding") is not None else "abandoned"
            supabase.table("protege_sessions").update(patch).eq("session_id", row["session_id"]).eq(
                "user_id", g.user_id
            ).execute()
            # A detour saved from it repeats part of its conversation.
            supabase.table("protege_sessions").update({"transcript": marker}).eq(
                "resurfaced_from", row["session_id"]
            ).eq("user_id", g.user_id).execute()
    except Exception:
        current_app.logger.exception("Could not delete protege chat %s", chat_id)
        return _error("Unable to delete the chat. Please try again.", 502)
    return _no_store({"deleted": len(rows)})


@bp.get("/api/protege/topics")
@require_auth
def topics():
    """?module_id= -> {topics, active}: what to teach, weakest first."""
    module_id = (request.args.get("module_id") or "").strip()
    if not module_id:
        return _error("module_id is required.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        found = _topics(g.user_id, module_id)
        active = _active_session(g.user_id, module_id)
    except Exception:
        current_app.logger.exception("Could not load protege topics for %s", module_id)
        return _error("Unable to load your topics. Please try again.", 502)
    return _no_store({"topics": found, "active": _shape(active) if active else None})


@bp.post("/api/protege/session")
@require_auth
def start_session():
    """{module_id, topic, teaching_week?} -> {session}.

    Resumes the module's active session when there is one, so a reload does
    not lose the transcript. The gate is advisory: a locked topic can still be
    taught, it just tells the student they would do better to revise first.
    """
    body = request.get_json(silent=True) or {}
    module_id = str(body.get("module_id") or "").strip()
    topic = str(body.get("topic") or "").strip()[:200]
    if not module_id or not topic:
        return _error("module_id and topic are required.", 400)
    week = body.get("teaching_week")
    week = int(week) if isinstance(week, (int, float)) and 1 <= int(week) <= 13 else None
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        supabase = get_supabase_admin()
        existing = _active_session(g.user_id, module_id)
        if existing:
            if existing["topic"] == topic:
                return _no_store({"session": _shape(existing), "resumed": True})
            # Switching topic ends the old session rather than stranding it;
            # the unique index allows only one active session per module.
            supabase.table("protege_sessions").update({"status": "abandoned"}).eq(
                "session_id", existing["session_id"]
            ).execute()
        row = {"user_id": g.user_id, "module_id": module_id, "topic": topic, "teaching_week": week}
        session = supabase.table("protege_sessions").insert(row).execute().data[0]
    except Exception:
        current_app.logger.exception("Could not start a protege session for %s", g.user_id)
        return _error("Unable to start the session. Please try again.", 502)
    return _no_store({"session": _shape(session), "resumed": False}), 201


@bp.post("/api/protege/turn")
@require_auth
def turn():
    """{session_id, explanation} -> {reply, replies, assessment, session, finished}.

    One teach-back turn: the invigilator marks what the student just said, then
    the classmates reply, the lead asking about the first gap it found. Two
    calls, in that order, because the question is only good if it targets a
    real weakness. `replies` are in speaking order, lead first; `reply` is the
    lead's alone.
    """
    body = request.get_json(silent=True) or {}
    session_id = str(body.get("session_id") or "").strip()
    explanation = str(body.get("explanation") or "").strip()[:MAX_EXPLANATION_CHARS]
    if not session_id or not explanation:
        return _error("session_id and explanation are required.", 400)
    try:
        session = _owned_session(g.user_id, session_id)
        if session is None:
            return _error("That session is not yours.", 404)
        if session["status"] != "active":
            return _error("That session has already finished.", 409)
    except Exception:
        current_app.logger.exception("Could not load protege session %s", session_id)
        return _error("Unable to load the session. Please try again.", 502)

    transcript = list(session.get("transcript") or [])
    transcript.append({"role": "user", "content": explanation})
    topic = session["topic"]
    # Read every turn, so a change made mid-topic applies from the next message.
    settings = _chat_settings(g.user_id, session["module_id"])
    resurface = session.get("resurface")
    if resurface and resurface.get("status") == "active":
        return _resurface_turn(session, transcript, resurface, explanation, settings)

    own = own_turns(transcript, resurface)
    materials = _materials(g.user_id, session["module_id"], f"{topic}\n{explanation}")
    answers = sum(1 for m in own if m["role"] == "user")
    classmates = active_classmates(settings)

    try:
        # A copy each time: the agents must see the session as it stands, and
        # appending the replies below must not reach back into what they were given.
        # The invigilator gets no settings: marking is the same for everyone.
        verdict = gemini.protege_invigilate(list(own), topic, materials)
        # Taught well (the same bar that used to start a detour), or talked
        # about long enough: this topic is done and the next one opens.
        finished = ready_to_resurface(answers, verdict, None) or answers >= settings["turns_per_topic"]
        replies = (
            []
            if finished
            else gemini.protege_group_turn(
                own_turns(transcript, resurface, events=True),
                topic,
                classmates,
                lead_of(classmates, answers)["id"],
                settings["creativity"],
                materials,
                verdict.get("gaps") or [],
            )
        )
    except gemini.GeminiNotConfigured:
        return _error("AI is not configured on the server (GEMINI_API_KEY).", 503)
    except gemini.GeminiError as err:
        return _error(str(err), err.status)
    except Exception:
        current_app.logger.exception("Protege turn failed for session %s", session_id)
        return _error("The AI could not respond. Please try again.", 502)

    patch = {
        "understanding": round(float(verdict["understanding"]), 2),
        "gaps": verdict.get("gaps") or [],
        "inaccuracies": verdict.get("inaccuracies") or [],
        "feedback": verdict.get("feedback"),
    }
    transcript.extend({"role": "assistant", **r} for r in replies)
    reply = replies[0]["content"] if replies else None
    patch["transcript"] = transcript
    if finished:
        patch["status"] = "complete"
    try:
        updated = (
            get_supabase_admin()
            .table("protege_sessions")
            .update(patch)
            .eq("session_id", session_id)
            .execute()
            .data[0]
        )
    except Exception:
        current_app.logger.exception("Could not save protege turn for %s", session_id)
        return _error("Unable to save your answer. Please try again.", 502)

    assessment = {
        "understanding": patch["understanding"],
        "accurate": bool(verdict.get("accurate")),
        "inaccuracies": patch["inaccuracies"],
        "gaps": patch["gaps"],
        "complete": bool(verdict.get("complete")),
        "feedback": patch["feedback"],
    }
    payload = {
        # `reply` is the lead's message, for a frontend from before groups.
        "reply": reply,
        "replies": replies,
        "assessment": assessment,
        "session": _shape(updated),
        "finished": finished,
    }
    if finished:
        # The next topic opens in the same reply. If that fails the topic is
        # still saved; the chat offers to ask again.
        try:
            module = ingest.user_module(g.user_id, session["module_id"])
            payload["next"] = (
                _shape(_open_segment(g.user_id, module, topic, _chat_id(session), settings)) if module else None
            )
        except NothingToAsk:
            payload["next"] = None
        except Exception as err:  # noqa: BLE001
            current_app.logger.warning("Could not open the next protege topic after %s: %s", session_id, err)
            payload["next"] = None
            payload["next_error"] = str(err) if isinstance(err, gemini.GeminiError) else "The next question could not be written."
    return _no_store(payload)


def _resurface_turn(session: dict, transcript: list[dict], resurface: dict, explanation: str, settings: dict):
    """A turn while Mentora is asking about the earlier topic (the legacy
    detour, single voice). Marked against that topic's materials, and handed
    back once it is covered or after RESURFACE_MAX_TURNS answers."""
    session_id = session["session_id"]
    earlier = resurface["topic"]
    detour = [m for m in transcript[resurface["start"] :] if not m.get("event")]
    materials = _materials(g.user_id, session["module_id"], f"{earlier}\n{explanation}")
    try:
        verdict = gemini.protege_invigilate(list(detour), earlier, materials)
        turns = int(resurface.get("turns") or 0) + 1
        done = bool(verdict.get("complete")) or turns >= RESURFACE_MAX_TURNS
        # No gaps on the last turn: the AI student thanks them and says back
        # what it now understands, which closes the detour naturally.
        reply = gemini.protege_student_turn(
            list(detour), earlier, materials, [] if done else verdict.get("gaps") or []
        )
    except gemini.GeminiNotConfigured:
        return _error("AI is not configured on the server (GEMINI_API_KEY).", 503)
    except gemini.GeminiError as err:
        return _error(str(err), err.status)
    except Exception:
        current_app.logger.exception("Protege resurface turn failed for session %s", session_id)
        return _error("The AI could not respond. Please try again.", 502)

    said = _said(settings["classmates"][0], reply)
    transcript.append(said)
    resurface = {
        **resurface,
        "turns": turns,
        "understanding": round(float(verdict["understanding"]), 2),
        "gaps": verdict.get("gaps") or [],
        "inaccuracies": verdict.get("inaccuracies") or [],
        "feedback": verdict.get("feedback"),
    }
    if done:
        resurface["status"] = "done"
        resurface["end"] = len(transcript)
        resurface["saved_session_id"] = _save_resurfaced(session, resurface, transcript[resurface["start"] :])
    try:
        updated = (
            get_supabase_admin()
            .table("protege_sessions")
            .update({"transcript": transcript, "resurface": resurface})
            .eq("session_id", session_id)
            .execute()
            .data[0]
        )
    except Exception:
        current_app.logger.exception("Could not save protege resurface turn for %s", session_id)
        return _error("Unable to save your answer. Please try again.", 502)
    # The headline assessment stays the session's own topic (unchanged by the
    # detour); the earlier topic's verdict travels in session.resurface.
    assessment = {
        "understanding": float(updated["understanding"]) if updated.get("understanding") is not None else 0.0,
        "accurate": not (updated.get("inaccuracies") or []),
        "inaccuracies": updated.get("inaccuracies") or [],
        "gaps": updated.get("gaps") or [],
        "complete": False,
        "feedback": updated.get("feedback"),
    }
    replies = [{k: said[k] for k in ("agent", "name", "content")}]
    return _no_store({"reply": reply, "replies": replies, "assessment": assessment, "session": _shape(updated)})


@bp.post("/api/protege/end")
@require_auth
def end_session():
    """{session_id, complete?} -> {session, mastery_recorded}.

    Completing records the invigilator's score as mastery for the topic's week
    (topic_mastery). Abandoning keeps the transcript but scores nothing, so
    walking away cannot lower the student's mastery.

    Ending while the AI student is still asking about an earlier topic closes
    that too: completing saves what the student said about it (if anything),
    abandoning saves nothing.
    """
    body = request.get_json(silent=True) or {}
    session_id = str(body.get("session_id") or "").strip()
    if not session_id:
        return _error("session_id is required.", 400)
    complete = body.get("complete", True) is not False
    try:
        session = _owned_session(g.user_id, session_id)
        if session is None:
            return _error("That session is not yours.", 404)
        if session["status"] != "active":
            return _no_store({"session": _shape(session), "mastery_recorded": False})
        scored = complete and session.get("understanding") is not None
        status = "complete" if scored else "abandoned"
        patch: dict = {"status": status}
        resurface = session.get("resurface")
        if resurface and resurface.get("status") == "active":
            transcript = session.get("transcript") or []
            resurface = {**resurface, "status": "done" if complete else "abandoned", "end": len(transcript)}
            if complete:
                resurface["saved_session_id"] = _save_resurfaced(session, resurface, transcript[resurface["start"] :])
            patch["resurface"] = resurface
        updated = (
            get_supabase_admin()
            .table("protege_sessions")
            .update(patch)
            .eq("session_id", session_id)
            .execute()
            .data[0]
        )
    except Exception:
        current_app.logger.exception("Could not end protege session %s", session_id)
        return _error("Unable to end the session. Please try again.", 502)
    return _no_store({"session": _shape(updated), "mastery_recorded": scored})
