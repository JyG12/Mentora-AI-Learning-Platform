"""Evaluation routes: record what the student answered, and read mastery back.

This is the loop the whiteboard design was built around and the one piece the
adaptive features all depend on:

    Evaluation Mode answer -> attempts -> user_week_mastery -\
                                                              topic_mastery -> the dashboard,
    Protege teach-back  -> protege_sessions --------------- /   the teaching gate,
                                                                and what gets resurfaced.

`attempts` and the `user_week_mastery` view already existed
(migrations/20260923000000_course_plan.sql); nothing wrote to them until now.
`topic_mastery` (20260923000200_protege_sessions.sql) averages the two modes,
so teaching a topic well counts the same as answering its questions well.

Scores are 0..1 whatever the question kind, so one average works across all of
them: an MCQ is right or wrong, a flashcard is the student's own rating, and a
short answer is the share of key ideas covered.

Like every other route here, the user comes only from the verified Bearer
token, the secret-key client does the querying, and a question is only
writable if its module sits in one of the caller's workspaces.

  POST /api/attempts            {question_id, score, answer?, mode?} -> {attempt, mastery}
  POST /api/mark                {question_id, answer} -> AI-marked short answer, recorded as an attempt
  GET  /api/mastery             -> {mastery: [...], weak: [...]}
  POST /api/quiz-sessions       a finished quiz and its score -> {session}
  GET  /api/quiz-sessions       ?module_id= -> {sessions: [...]}, newest first
"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

import gemini
import ingest
from auth import require_auth
from supabase_client import get_supabase_admin

bp = Blueprint("evaluation", __name__)

# At or above this a topic counts as mastered, and it is also the bar the
# charter's Protege Mode gate uses to decide a student may teach the topic.
MASTERY_THRESHOLD = 0.8
# Below this the topic is weak enough to be worth resurfacing.
WEAK_THRESHOLD = 0.5

MAX_ANSWER_CHARS = 4000
# 'quiz' | 'flashcards' | 'protege' | ... kept free-form, as the column is.
MAX_MODE_CHARS = 32


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


def _owned_question(user_id: str, question_id: str) -> dict | None:
    """The question row if its module belongs to the caller, else None.

    One query: the inner join on workspaces makes a question in someone
    else's classroom simply not come back."""
    data = (
        get_supabase_admin()
        .table("questions")
        .select("question_id, module_id, teaching_week, modules!inner(workspace_id, workspaces!inner(user_id))")
        .eq("question_id", question_id)
        .eq("modules.workspaces.user_id", user_id)
        .limit(1)
        .execute()
        .data
    )
    return data[0] if data else None


def _state(score: float) -> str:
    """The frontend's MasteryState (src/types.ts)."""
    if score >= MASTERY_THRESHOLD:
        return "Mastered"
    if score >= WEAK_THRESHOLD:
        return "Learning"
    return "New"


def _mastery_rows(user_id: str) -> list[dict]:
    """The caller's mastery per module and week, labelled for display.

    Reads topic_mastery (20260923000200_protege_sessions.sql), which unions
    Evaluation attempts with completed Protege teach-back sessions, then joins
    the module's name so the dashboard can label each bar. `sources` says which
    modes contributed, so the UI can show that a topic was taught, not just
    quizzed.
    """
    supabase = get_supabase_admin()
    rows = supabase.table("topic_mastery").select("*").eq("user_id", user_id).execute().data
    if not rows:
        return []
    module_ids = sorted({r["module_id"] for r in rows})
    modules = (
        supabase.table("modules")
        .select("module_id, module_code, name")
        .in_("module_id", module_ids)
        .execute()
        .data
    )
    by_id = {m["module_id"]: m for m in modules}
    out = []
    for row in rows:
        module = by_id.get(row["module_id"]) or {}
        code = module.get("module_code") or ""
        label = module.get("name") or code
        week = row.get("teaching_week")
        if week:
            label = f"{label} · Week {week}"
        score = float(row.get("mastery") or 0)
        out.append(
            {
                "module_id": row["module_id"],
                "module_code": code,
                "teaching_week": week,
                "label": label,
                "items": row.get("items") or 0,
                "sources": row.get("sources") or [],
                "score": round(score, 2),
                "percent": round(score * 100),
                "state": _state(score),
            }
        )
    # Weakest first: what needs work is what the student should see at the top.
    out.sort(key=lambda r: (r["score"], r["label"]))
    return out


@bp.post("/api/attempts")
@require_auth
def record_attempt():
    """{question_id, score, answer?, mode?} -> {attempt, mastery}.

    score is 0..1. The response carries the caller's refreshed mastery so the
    dashboard updates without a second round trip.
    """
    body = request.get_json(silent=True) or {}
    question_id = str(body.get("question_id") or "").strip()
    if not question_id:
        return _error("question_id is required.", 400)
    raw_score = body.get("score")
    if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
        return _error("score must be a number between 0 and 1.", 400)
    score = float(raw_score)
    if not 0 <= score <= 1:
        return _error("score must be a number between 0 and 1.", 400)

    answer = body.get("answer")
    answer = str(answer)[:MAX_ANSWER_CHARS] if answer is not None else None
    mode = str(body.get("mode") or "").strip()[:MAX_MODE_CHARS] or None

    try:
        question = _owned_question(g.user_id, question_id)
        if question is None:
            return _error("That question is not yours.", 404)
        row = {
            "user_id": g.user_id,
            "question_id": question_id,
            "answer": answer,
            # The column is numeric(3,2): two decimals is all it keeps.
            "score": round(score, 2),
            "mode": mode,
        }
        attempt = get_supabase_admin().table("attempts").insert(row).execute().data[0]
        mastery = _mastery_rows(g.user_id)
        weak = _weak_questions(g.user_id)
    except Exception:
        current_app.logger.exception("Could not record an attempt for %s", g.user_id)
        return _error("Unable to save your answer. Please try again.", 502)
    # weak too, so the reminders list updates with the answer that changed it.
    return _no_store({"attempt": attempt, "mastery": mastery, "weak": weak})


@bp.get("/api/mastery")
@require_auth
def mastery():
    """Bearer token -> {mastery, weak}.

    `mastery` is every module and week the student has answered anything in,
    weakest first. `weak` is the questions they most recently got wrong, which
    is what Protege Mode should resurface.
    """
    try:
        rows = _mastery_rows(g.user_id)
        weak = _weak_questions(g.user_id)
    except Exception:
        current_app.logger.exception("Could not load mastery for %s", g.user_id)
        return _error("Unable to load your progress. Please try again.", 502)
    return _no_store({"mastery": rows, "weak": weak})


# How many weak questions to return; enough for a resurfacing queue, not a dump.
WEAK_LIMIT = 20


def _weak_questions(user_id: str) -> list[dict]:
    """Questions whose most recent attempt scored below the weak threshold.

    The view averages, so it cannot say *which* question was missed; this walks
    the attempts themselves, newest first, and keeps the latest per question.
    """
    supabase = get_supabase_admin()
    attempts = (
        supabase.table("attempts")
        .select("attempt_id, question_id, score, mode, answered_at")
        .eq("user_id", user_id)
        .order("answered_at", desc=True)
        .order("attempt_id", desc=True)
        .limit(500)
        .execute()
        .data
    )
    latest: dict[str, dict] = {}
    for a in attempts:
        latest.setdefault(a["question_id"], a)
    missed = [a for a in latest.values() if float(a["score"] or 0) < WEAK_THRESHOLD]
    if not missed:
        return []
    missed.sort(key=lambda a: a["answered_at"], reverse=True)
    missed = missed[:WEAK_LIMIT]
    questions = (
        supabase.table("questions")
        .select("question_id, module_id, kind, prompt, teaching_week")
        .in_("question_id", [a["question_id"] for a in missed])
        .execute()
        .data
    )
    by_id = {q["question_id"]: q for q in questions}
    out = []
    for a in missed:
        question = by_id.get(a["question_id"])
        if question is None:
            continue
        out.append(
            {
                "question_id": a["question_id"],
                "module_id": question["module_id"],
                "kind": question["kind"],
                "prompt": question["prompt"],
                "teaching_week": question.get("teaching_week"),
                "score": float(a["score"] or 0),
                "mode": a.get("mode"),
                "answered_at": a["answered_at"],
            }
        )
    return out


@bp.post("/api/mark")
@require_auth
def mark():
    """{question_id, answer} -> {score, covered, missing, feedback, mastery}.

    Gemini marks a short answer against the stored model answer and key ideas
    (gemini.mark_answer), then the mark is recorded as an attempt exactly as
    the browser's own keyword marking would be. The browser falls back to
    keyword marking when this fails, so an AI outage never blocks the quiz.
    """
    body = request.get_json(silent=True) or {}
    question_id = str(body.get("question_id") or "").strip()
    answer = str(body.get("answer") or "").strip()[:MAX_ANSWER_CHARS]
    if not question_id or not answer:
        return _error("question_id and answer are required.", 400)
    try:
        owned = _owned_question(g.user_id, question_id)
        if owned is None:
            return _error("That question is not yours.", 404)
        rows = (
            get_supabase_admin()
            .table("questions")
            .select("kind, prompt, answer, keywords")
            .eq("question_id", question_id)
            .limit(1)
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Could not load question %s", question_id)
        return _error("Unable to load the question. Please try again.", 502)
    if not rows or rows[0]["kind"] != "short_answer":
        return _error("Only short-answer questions can be marked.", 400)
    question = rows[0]
    try:
        verdict = gemini.mark_answer(question["prompt"], question.get("answer") or "", question.get("keywords") or [], answer)
    except gemini.GeminiNotConfigured:
        return _error("AI is not configured on the server (GEMINI_API_KEY).", 503)
    except gemini.GeminiError as err:
        return _error(str(err), err.status)
    except Exception:
        current_app.logger.exception("Marking failed for %s", question_id)
        return _error("The AI could not mark this answer. Please try again.", 502)
    try:
        get_supabase_admin().table("attempts").insert(
            {"user_id": g.user_id, "question_id": question_id, "answer": answer, "score": round(verdict["score"], 2), "mode": "short_answer"}
        ).execute()
        mastery = _mastery_rows(g.user_id)
        weak = _weak_questions(g.user_id)
    except Exception:
        current_app.logger.exception("Could not record the marked attempt for %s", g.user_id)
        return _error("Marked, but the result could not be saved. Please try again.", 502)
    return _no_store({**verdict, "mastery": mastery, "weak": weak})


QUIZ_SESSION_COLUMNS = "session_id, module_id, mode, week_from, week_to, label, total, correct, started_at, finished_at"
MAX_LABEL_CHARS = 120
MAX_SESSIONS = 50


def _week(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 13 else None


@bp.post("/api/quiz-sessions")
@require_auth
def finish_quiz():
    """{module_id, total, correct, mode?, week_from?, week_to?, label?, started_at?}
    -> {session}. Written once, when the quiz ends, so an abandoned quiz
    leaves no row behind."""
    body = request.get_json(silent=True) or {}
    module_id = str(body.get("module_id") or "").strip()
    total, correct = body.get("total"), body.get("correct")
    if not module_id:
        return _error("module_id is required.", 400)
    if (
        not isinstance(total, int) or isinstance(total, bool) or total < 1
        or not isinstance(correct, int) or isinstance(correct, bool) or not 0 <= correct <= total
    ):
        return _error("total must be a positive whole number and correct between 0 and total.", 400)
    row = {
        "user_id": g.user_id,
        "module_id": module_id,
        "mode": str(body.get("mode") or "quiz").strip()[:MAX_MODE_CHARS] or "quiz",
        "week_from": _week(body.get("week_from")),
        "week_to": _week(body.get("week_to")),
        "label": str(body.get("label") or "").strip()[:MAX_LABEL_CHARS] or None,
        "total": total,
        "correct": correct,
        "started_at": str(body.get("started_at") or "").strip() or None,
    }
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        session = get_supabase_admin().table("quiz_sessions").insert(row).execute().data[0]
    except Exception:
        current_app.logger.exception("Could not save a quiz session for %s", g.user_id)
        return _error("Unable to save your quiz result. Please try again.", 502)
    return _no_store({"session": session})


@bp.get("/api/quiz-sessions")
@require_auth
def list_quizzes():
    """?module_id= -> {sessions}: the caller's finished quizzes, newest first."""
    module_id = (request.args.get("module_id") or "").strip()
    try:
        query = (
            get_supabase_admin().table("quiz_sessions").select(QUIZ_SESSION_COLUMNS)
            .eq("user_id", g.user_id)
        )
        if module_id:
            query = query.eq("module_id", module_id)
        sessions = query.order("finished_at", desc=True).limit(MAX_SESSIONS).execute().data
    except Exception:
        current_app.logger.exception("Could not list quiz sessions for %s", g.user_id)
        return _error("Unable to load your quiz history. Please try again.", 502)
    return _no_store({"sessions": sessions})
