"""AI routes: deck synthesis and Protege chat, both answered by Gemini with
the server's key. Every route needs a signed-in user so the key is never
spent anonymously."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

import gemini
import ingest
from auth import require_auth
from supabase_client import get_supabase_admin

bp = Blueprint("ai", __name__)

# Anything shorter is a scan or an empty file, not a document worth a deck.
MIN_TEXT_CHARS = 200
MAX_CHAT_MESSAGES = 30
MAX_CONTEXT_CHARS = 20_000


def _ai_error(err: Exception):
    if isinstance(err, gemini.GeminiNotConfigured):
        return jsonify({"error": "AI is not configured on the server (GEMINI_API_KEY)."}), 503
    if isinstance(err, gemini.GeminiError):
        return jsonify({"error": str(err)}), err.status
    current_app.logger.exception("AI call failed")
    return jsonify({"error": "The AI service failed. Please try again."}), 502


# Uploads whose questions show how the module is examined.
STYLE_SOURCE_TYPES = ("tutorial", "quiz", "midterm", "final")


# How much of each tutorial or paper goes to the model as a template, and how many.
EXAMPLE_CHARS = 3000
MAX_EXAMPLES = 3


def question_styles(user_id: str, module_id: str, week: int | None = None) -> dict:
    """What the module's tutorials and past papers ask: the labels read at
    upload time (course_plan.analyse_upload -> question_types / _trends) and
    excerpts of the questions themselves, to use as templates.

    With a week, that week's tutorial comes first; otherwise the newest. Returns
    {"question_types", "question_trends", "sources", "examples": [{title, week, text}]}.
    Empty when the module has no such uploads, or is not the caller's.
    """
    empty = {"question_types": [], "question_trends": [], "sources": 0, "examples": []}
    if not module_id or ingest.user_module(user_id, module_id) is None:
        return empty
    rows = (
        get_supabase_admin()
        .table("module_contents")
        .select("content_type, title, week_number, question_types, question_trends, body, created_at")
        .eq("module_id", module_id)
        .in_("content_type", list(STYLE_SOURCE_TYPES))
        .order("created_at", desc=True)
        .execute()
        .data
    )
    types: list[str] = []
    trends: list[str] = []
    for row in rows:
        for label in row.get("question_types") or []:
            if label and label.lower() not in (t.lower() for t in types):
                types.append(label)
        trend = (row.get("question_trends") or "").strip()
        if trend:
            trends.append(trend)
    # Same week first, then tutorials before papers, then newest.
    order = {"tutorial": 0, "quiz": 1, "midterm": 2, "final": 3}
    ranked = sorted(
        rows,
        key=lambda r: (0 if week is not None and r.get("week_number") == week else 1, order.get(r["content_type"], 9)),
    )
    examples = [
        {"title": r.get("title"), "week": r.get("week_number"), "text": (r.get("body") or "")[:EXAMPLE_CHARS]}
        for r in ranked[:MAX_EXAMPLES]
        if (r.get("body") or "").strip()
    ]
    return {"question_types": types[:10], "question_trends": trends[:4], "sources": len(rows), "examples": examples}


def _stored_upload(user_id: str, module_id: str, content_id: str) -> dict:
    """One of the caller's uploads (body, week_number, week_to, week_confirmed), or {}."""
    if not module_id or not content_id:
        return {}
    try:
        if ingest.user_module(user_id, module_id) is None:
            return {}
        rows = (
            get_supabase_admin()
            .table("module_contents")
            .select("body, week_number, week_to, week_confirmed")
            .eq("content_id", content_id)
            .eq("module_id", module_id)
            .limit(1)
            .execute()
            .data
        )
    except Exception:  # noqa: BLE001 - the text sent with the request still stands
        current_app.logger.exception("Could not read stored upload %s", content_id)
        return {}
    return rows[0] if rows else {}


@bp.post("/api/synthesise")
@require_auth
def synthesise():
    """{"text", "difficulty"?, "module_id"?, "content_id"?} -> {mcq, fc, sa, topics, difficulty, style}.

    difficulty is easy | medium | hard. With a module_id the questions are set
    in the style of that module's tutorials and past papers (question_styles).
    With a content_id of that module as well, the deck is written from the
    whole stored upload rather than from `text`, which need not be sent: the
    browser only keeps an excerpt of an upload once the page is reloaded.
    """
    body = request.get_json(silent=True) or {}
    text = str(body.get("text") or "").strip()
    content_id = str(body.get("content_id") or "").strip()
    stored = _stored_upload(g.user_id, str(body.get("module_id") or "").strip(), content_id)
    if len(stored.get("body") or "") >= MIN_TEXT_CHARS:
        text = stored["body"].strip()
    if len(text) < MIN_TEXT_CHARS:
        return jsonify({"error": f"Need at least {MIN_TEXT_CHARS} characters of text to build a deck."}), 400
    difficulty = str(body.get("difficulty") or gemini.DEFAULT_DIFFICULTY).strip().lower()
    if difficulty not in gemini.DIFFICULTIES:
        return jsonify({"error": "difficulty must be easy, medium or hard."}), 400
    module_id = str(body.get("module_id") or "").strip()
    valid = lambda v: int(v) if isinstance(v, (int, float)) and 1 <= int(v) <= 13 else None  # noqa: E731
    week, week_to = valid(body.get("week")), valid(body.get("week_to"))
    if stored:
        # The weeks the upload was filed under, not whatever the browser kept.
        week, week_to = valid(stored.get("week_number")), valid(stored.get("week_to"))
    style = {"question_types": [], "question_trends": [], "sources": 0, "examples": []}
    weeks: list[dict] = []
    if module_id:
        try:
            style = question_styles(g.user_id, module_id, week)
            weeks = (
                get_supabase_admin()
                .table("module_weeks")
                .select("teaching_week, lecture_topic, tutorial_topic")
                .eq("module_id", module_id)
                .order("teaching_week")
                .execute()
                .data
            )
        except Exception:  # noqa: BLE001 - a style hint, never a gate
            current_app.logger.exception("Could not read question styles for %s", module_id)
    try:
        deck = gemini.synthesise_deck(
            text, difficulty, style["question_types"], style["question_trends"], style.get("examples"),
            weeks, week, week_to,
        )
    except Exception as err:  # noqa: BLE001
        return _ai_error(err)
    spans = deck.get("week_spans") or []
    if stored and spans and not stored.get("week_confirmed"):
        # Matching the notes to the plan page by page places them better than
        # the guess they were filed with.
        first, last = spans[0]["week"], spans[-1]["week"]
        try:
            get_supabase_admin().table("module_contents").update(
                {"week_number": first, "week_to": last if last > first else None}
            ).eq("content_id", content_id).execute()
        except Exception:  # noqa: BLE001
            current_app.logger.exception("Could not refile %s by week", content_id)
    # The excerpts are for the model; the browser only needs to know they were used.
    deck["style"] = {**style, "examples": [{"title": e["title"], "week": e["week"]} for e in style.get("examples", [])]}
    return jsonify(deck)


@bp.get("/api/classrooms/<module_id>/question-styles")
@require_auth
def styles(module_id: str):
    """-> {question_types, question_trends, sources}: how this module examines,
    from its tutorials and past papers, for the quiz settings panel."""
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return jsonify({"error": "That module is not yours."}), 404
        styles = question_styles(g.user_id, module_id)
        styles["examples"] = [{"title": e["title"], "week": e["week"]} for e in styles["examples"]]
        return jsonify(styles)
    except Exception:
        current_app.logger.exception("Could not read question styles for %s", module_id)
        return jsonify({"error": "Unable to read the question styles. Please try again."}), 502


@bp.post("/api/chat")
@require_auth
def chat():
    """{"messages": [{"role", "content"}], "context": "...", "module_id": "..."} -> {"reply", "sources"}.

    With a module_id the question is embedded and the module's closest
    chunks are put in front of the frontend's context, so Protege answers
    from the relevant part of the uploads rather than the first few
    thousand characters."""
    body = request.get_json(silent=True) or {}
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return jsonify({"error": "Request body must include 'messages'"}), 400
    clean = []
    for m in messages[-MAX_CHAT_MESSAGES:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            return jsonify({"error": "Each message needs a role of 'user' or 'assistant' and content"}), 400
        content = str(m.get("content") or "").strip()
        if content:
            clean.append({"role": m["role"], "content": content})
    if not clean or clean[-1]["role"] != "user":
        return jsonify({"error": "The last message must be from the user"}), 400
    context = str(body.get("context") or "")[:MAX_CONTEXT_CHARS]
    module_id = str(body.get("module_id") or "").strip()
    sources: list[dict] = []
    if module_id:
        try:
            hits = ingest.relevant_passages(g.user_id, module_id, clean[-1]["content"])
            for hit in hits:
                sources.append(
                    {
                        "chunk_id": hit["chunk_id"],
                        "document_id": hit["document_id"],
                        "similarity": round(float(hit["similarity"]), 3),
                        # A preview for the UI; the model gets the whole passage below.
                        "text": hit["text"][:300],
                    }
                )
            if hits:
                excerpts = "\n\n".join(f"[{i + 1}] {hit['text']}" for i, hit in enumerate(hits))
                context = ("RELEVANT EXCERPTS FROM THE UPLOADS:\n" + excerpts + "\n\n" + context)[:MAX_CONTEXT_CHARS]
        except Exception:  # noqa: BLE001 - retrieval is an aid, not a gate
            current_app.logger.exception("Retrieval failed for module %s", module_id)
    try:
        return jsonify({"reply": gemini.chat(clean, context), "sources": sources})
    except Exception as err:  # noqa: BLE001
        return _ai_error(err)
