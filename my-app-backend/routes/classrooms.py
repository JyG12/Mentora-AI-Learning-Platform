"""Classroom routes: the frontend's classrooms, backed by the modules tables.

A classroom is a modules row plus what hangs off it: its learning outcomes
(learning_outcomes), its uploaded materials (module_contents + documents)
and its deck (questions). The pages never talk to Supabase; like
/api/dashboard, every route here takes the user id from the verified Bearer
token only, queries with the secret key and scopes every read and write to
that user's workspaces.

  GET    /api/classrooms                    all of the caller's classrooms, fully loaded
  POST   /api/classrooms                    {name, code, color?} -> a new classroom
  PATCH  /api/classrooms/<id>               {name?, color?, touch?} -> the classroom
  DELETE /api/classrooms/<id>
  PUT    /api/classrooms/<id>/outcomes      {outcomes: [{outcome_id?, text, completed, status?}]}
  PUT    /api/classrooms/<id>/deck          {content_id?, mcq, fc, sa, topics} -> the module's deck

Outcomes carry a status: AI suggestions from the course outline arrive
'pending' (routes/plan.py) and the student confirms or dismisses them; a
dismissed one is kept as a tombstone so the next extraction does not suggest
it again.

Schema: migrations/20260923000100_classrooms.sql.
"""

from __future__ import annotations

import random
import re
from datetime import datetime, timezone

from flask import Blueprint, current_app, g, jsonify, request

import ingest
import routes.schedule as schedule_routes
from auth import require_auth
from gemini import shuffle_options
from supabase_client import get_supabase_admin

bp = Blueprint("classrooms", __name__)

MODULE_COLUMNS = "module_id, workspace_id, module_code, name, color, icon, last_accessed_at, created_at"
OUTCOME_COLUMNS = "outcome_id, module_id, position, outcome_text, completed, status, source, created_at"
CONTENT_COLUMNS = (
    "content_id, module_id, content_type, title, week_number, week_to, excerpt, topics, topic_weeks, created_at, "
    "summary, question_types, question_trends, "
    "documents(document_id, original_filename, mime_type, size_bytes, page_count)"
)
QUESTION_COLUMNS = "question_id, module_id, content_id, teaching_week, kind, prompt, options, answer, explanation, keywords, created_at"

# The folder colours the frontend rotates through when a module has none.
DEFAULT_COLORS = ["#0b66c3", "#e08a00", "#1f9d57", "#7a4cc2", "#c2410c", "#0e7490"]
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
# The icons a student can give a module (src/components/moduleIcons.tsx draws
# them); none stored is the default screen.
MODULE_ICONS = {
    "screen", "book", "flask", "atom", "calculator", "code", "chart", "globe",
    "brain", "palette", "music", "gear", "leaf", "scale", "briefcase", "pen",
}

MAX_NAME = 120
MAX_CODE = 32
MAX_OUTCOMES = 100
MAX_OUTCOME_CHARS = 500
MAX_QUESTIONS_PER_KIND = 200
MAX_TOPICS = 8


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# -- shaping ---------------------------------------------------------------


def _outcome(row: dict) -> dict:
    return {
        "outcome_id": row["outcome_id"],
        "text": row["outcome_text"],
        "completed": bool(row.get("completed")),
        "position": row.get("position"),
        # 'pending' rows are AI suggestions from the course outline awaiting the
        # student's tick or cross; 'user' rows are ones they typed themselves.
        "status": row.get("status") or "confirmed",
        "source": row.get("source") or "user",
    }


def _material(row: dict) -> dict:
    docs = row.get("documents") or []
    doc = docs[0] if docs else {}
    return {
        "content_id": row["content_id"],
        "content_type": row["content_type"],
        "title": row["title"],
        "week_number": row.get("week_number"),
        "week_to": row.get("week_to"),
        "extract": row.get("excerpt") or "",
        "topics": row.get("topics") or [],
        "topic_weeks": row.get("topic_weeks") or [],
        # What AI read off the upload: a summary, and for tutorials and past
        # papers the kinds of question it asks (course_plan.analyse_upload).
        "summary": row.get("summary") or "",
        "question_types": row.get("question_types") or [],
        "question_trends": row.get("question_trends") or "",
        "created_at": row["created_at"],
        "document_id": doc.get("document_id"),
        "original_filename": doc.get("original_filename"),
        "mime_type": doc.get("mime_type"),
        "size_bytes": doc.get("size_bytes"),
        "page_count": doc.get("page_count"),
    }


def _deck(questions: list[dict], contents: list[dict]) -> dict | None:
    """questions rows -> the frontend's Deck shape, or None when there are none.

    Each item carries its `id` (questions.question_id) so the Evaluation tab can
    record an attempt against the question it just asked."""
    mcq, fc, sa = [], [], []
    for q in questions:
        if q["kind"] == "mcq":
            options = q.get("options") or []
            try:
                answer = int(q["answer"])
            except (TypeError, ValueError):
                answer = 0
            if len(options) < 2:
                continue
            if not 0 <= answer < len(options):
                answer = 0
            # Decks saved before options were shuffled at generation have the
            # right answer in slot 2 or 3 almost every time. Seeding on the
            # question id gives each question a fixed order across loads, so
            # the answer key the client checks against never moves under it.
            options, answer = shuffle_options(options, answer, random.Random(q["question_id"]))
            mcq.append(
                {
                    "id": q["question_id"],
                    "week": q.get("teaching_week"),
                    "q": q["prompt"],
                    "o": options,
                    "a": answer,
                    "ex": q.get("explanation") or "",
                }
            )
        elif q["kind"] == "flashcard":
            fc.append({"id": q["question_id"], "week": q.get("teaching_week"), "q": q["prompt"], "a": q["answer"]})
        elif q["kind"] == "short_answer":
            sa.append(
                {
                    "id": q["question_id"],
                    "week": q.get("teaching_week"),
                    "q": q["prompt"],
                    "keys": q.get("keywords") or [],
                    "model": q["answer"],
                }
            )
    if not mcq and not fc:
        return None
    # Topics from the newest uploads first, deduplicated, capped like the frontend does.
    topics: list[str] = []
    for c in sorted(contents, key=lambda c: c["created_at"], reverse=True):
        for t in c.get("topics") or []:
            if t not in topics:
                topics.append(t)
    return {"mcq": mcq, "fc": fc, "sa": sa, "topics": topics[:MAX_TOPICS]}


def _classroom(module: dict, index: int, outcomes: list[dict], contents: list[dict], questions: list[dict]) -> dict:
    contents = sorted(contents, key=lambda c: c["created_at"], reverse=True)
    return {
        "module_id": module["module_id"],
        "workspace_id": module["workspace_id"],
        "module_code": module["module_code"],
        "name": module.get("name") or module["module_code"],
        "color": module.get("color") or DEFAULT_COLORS[index % len(DEFAULT_COLORS)],
        "icon": module.get("icon"),
        "last_accessed_at": module.get("last_accessed_at"),
        "created_at": module["created_at"],
        "outcomes": [_outcome(o) for o in sorted(outcomes, key=lambda o: (o.get("position") or 0, o["created_at"]))],
        "materials": [_material(c) for c in contents],
        # The newest upload's text, which Protege chat and re-synthesis start from.
        "extract": next((c.get("excerpt") for c in contents if c.get("excerpt")), "") or "",
        "deck": _deck(questions, contents),
    }


# -- loading ---------------------------------------------------------------


def _user_modules(user_id: str) -> list[dict]:
    """Every module in the caller's workspaces, most recently opened first."""
    supabase = get_supabase_admin()
    workspace_ids = [
        w["workspace_id"]
        for w in supabase.table("workspaces").select("workspace_id").eq("user_id", user_id).execute().data
    ]
    if not workspace_ids:
        return []
    modules = supabase.table("modules").select(MODULE_COLUMNS).in_("workspace_id", workspace_ids).execute().data
    modules.sort(key=lambda m: (m.get("last_accessed_at") or "", m["created_at"]), reverse=True)
    return modules


def _load(module_ids: list[str]) -> tuple[dict, dict, dict]:
    """Outcomes, contents and questions for the given modules, grouped by module id."""
    supabase = get_supabase_admin()
    by_module = lambda rows: _group(rows, "module_id")  # noqa: E731
    if not module_ids:
        return {}, {}, {}
    outcomes = (
        supabase.table("learning_outcomes")
        .select(OUTCOME_COLUMNS)
        .in_("module_id", module_ids)
        .neq("status", "dismissed")
        .execute()
        .data
    )
    contents = supabase.table("module_contents").select(CONTENT_COLUMNS).in_("module_id", module_ids).execute().data
    questions = (
        supabase.table("questions")
        .select(QUESTION_COLUMNS)
        .in_("module_id", module_ids)
        .order("teaching_week", nullsfirst=False)
        .order("created_at")
        .order("question_id")
        .execute()
        .data
    )
    return by_module(outcomes), by_module(contents), by_module(questions)


def _group(rows: list[dict], key: str) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row[key], []).append(row)
    return grouped


def _one(user_id: str, module_id: str) -> dict | None:
    """One fully loaded classroom, or None when it is not the caller's."""
    module = ingest.user_module(user_id, module_id)
    if module is None:
        return None
    row = (
        get_supabase_admin().table("modules").select(MODULE_COLUMNS).eq("module_id", module_id).limit(1).execute().data
    )
    if not row:
        return None
    outcomes, contents, questions = _load([module_id])
    index = next((i for i, m in enumerate(_user_modules(user_id)) if m["module_id"] == module_id), 0)
    return _classroom(row[0], index, outcomes.get(module_id, []), contents.get(module_id, []), questions.get(module_id, []))


def _no_store(payload):
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


# -- routes ----------------------------------------------------------------


@bp.get("/api/classrooms")
@require_auth
def list_classrooms():
    """Bearer token -> {classrooms: [...]}: the caller's modules with their
    outcomes, materials, latest excerpt and deck."""
    try:
        modules = _user_modules(g.user_id)
        outcomes, contents, questions = _load([m["module_id"] for m in modules])
    except Exception:
        current_app.logger.exception("Classrooms query failed for %s", g.user_id)
        return _error("Unable to load your modules. Please try again.", 502)
    classrooms = [
        _classroom(m, i, outcomes.get(m["module_id"], []), contents.get(m["module_id"], []), questions.get(m["module_id"], []))
        for i, m in enumerate(modules)
    ]
    return _no_store({"classrooms": classrooms})


@bp.post("/api/classrooms")
@require_auth
def create_classroom():
    """{name, code, color?, icon?} -> the new classroom (201). The module goes in the
    caller's default workspace; a code already used there is a 409."""
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()[:MAX_NAME]
    code = str(body.get("code") or "").strip().upper()[:MAX_CODE]
    color = str(body.get("color") or "").strip()
    icon = str(body.get("icon") or "").strip()
    if not name:
        return _error("Give the module a name.", 400)
    if color and not HEX_COLOR.match(color):
        return _error("color must be a hex colour like #0b66c3.", 400)
    if icon and icon not in MODULE_ICONS:
        return _error("That is not one of the module icons.", 400)
    try:
        supabase = get_supabase_admin()
        workspace = ingest.default_workspace(g.user_id)
        taken = {
            row["module_code"]
            for row in supabase.table("modules")
            .select("module_code")
            .eq("workspace_id", workspace["workspace_id"])
            .execute()
            .data
        }
        if not code:
            # No code given: the default one, numbered past any already used,
            # so a second code-less module is not refused as a duplicate.
            code = ingest.DEFAULT_MODULE_CODE
            n = 2
            while code in taken:
                code = f"{ingest.DEFAULT_MODULE_CODE}-{n}"
                n += 1
        elif code in taken:
            return _error(f"You already have a module with the code {code}.", 409)
        if not color:
            count = len(_user_modules(g.user_id))
            color = DEFAULT_COLORS[count % len(DEFAULT_COLORS)]
        row = {
            "workspace_id": workspace["workspace_id"],
            "module_code": code,
            "name": name,
            "color": color,
            "last_accessed_at": _now(),
        }
        if icon:
            row["icon"] = icon
        module = supabase.table("modules").insert(row).execute().data[0]
        classroom = _one(g.user_id, module["module_id"])
    except Exception:
        current_app.logger.exception("Could not create a classroom for %s", g.user_id)
        return _error("Unable to create the module. Please try again.", 502)
    return jsonify({"classroom": classroom}), 201


@bp.patch("/api/classrooms/<module_id>")
@require_auth
def update_classroom(module_id: str):
    """{name?, color?, icon?, touch?: true} -> the classroom. touch records that the
    student opened it (last_accessed_at)."""
    body = request.get_json(silent=True) or {}
    patch: dict = {}
    if "name" in body:
        name = str(body.get("name") or "").strip()[:MAX_NAME]
        if not name:
            return _error("The module name cannot be empty.", 400)
        patch["name"] = name
    if "color" in body:
        color = str(body.get("color") or "").strip()
        if not HEX_COLOR.match(color):
            return _error("color must be a hex colour like #0b66c3.", 400)
        patch["color"] = color
    if "icon" in body:
        icon = str(body.get("icon") or "").strip()
        if icon and icon not in MODULE_ICONS:
            return _error("That is not one of the module icons.", 400)
        patch["icon"] = icon or None
    if body.get("touch"):
        patch["last_accessed_at"] = _now()
    if not patch:
        return _error("Nothing to update.", 400)
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        get_supabase_admin().table("modules").update(patch).eq("module_id", module_id).execute()
        classroom = _one(g.user_id, module_id)
    except Exception:
        current_app.logger.exception("Could not update classroom %s", module_id)
        return _error("Unable to update the module. Please try again.", 502)
    return _no_store({"classroom": classroom})


@bp.delete("/api/classrooms/<module_id>")
@require_auth
def delete_classroom(module_id: str):
    """Delete the classroom and everything filed under it (the FKs cascade)."""
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        get_supabase_admin().table("modules").delete().eq("module_id", module_id).execute()
    except Exception:
        current_app.logger.exception("Could not delete classroom %s", module_id)
        return _error("Unable to delete the module. Please try again.", 502)
    return jsonify({"deleted": module_id})


@bp.delete("/api/classrooms/<module_id>/contents/<content_id>")
@require_auth
def delete_content(module_id: str, content_id: str):
    """Delete one upload and everything made from it: its stored files, the
    questions in its deck, the assessments and outcomes read from it, and its
    job record. The detail row, document, extraction, chunks and outcomes go
    with module_contents through their cascades; the rest is done here because
    those foreign keys are set null rather than cascading."""
    db = get_supabase_admin()
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        content = (
            db.table("module_contents").select("content_id")
            .eq("content_id", content_id).eq("module_id", module_id)
            .limit(1).execute().data
        )
        if not content:
            return _error("That file is not in this module.", 404)

        # Stored objects first: once the rows are gone nothing points at them.
        documents = (
            db.table("documents").select("document_id, storage_bucket, storage_path")
            .eq("content_id", content_id).execute().data or []
        )
        objects: dict[str, list[str]] = {}
        for doc in documents:
            if doc.get("storage_bucket") and doc.get("storage_path"):
                objects.setdefault(doc["storage_bucket"], []).append(doc["storage_path"])
        document_ids = [d["document_id"] for d in documents]
        if document_ids:
            extractions = (
                db.table("document_extractions").select("payload_uri")
                .in_("document_id", document_ids).execute().data or []
            )
            for ex in extractions:
                bucket, _, path = (ex.get("payload_uri") or "").partition("/")
                if bucket and path:
                    objects.setdefault(bucket, []).append(path)
        for bucket, paths in objects.items():
            try:
                db.storage.from_(bucket).remove(paths)
            except Exception:
                # An orphaned object is untidy, not wrong: carry on with the rows.
                current_app.logger.exception("Could not remove %s objects for content %s", bucket, content_id)

        # Attempts on these questions cascade with them.
        db.table("questions").delete().eq("content_id", content_id).execute()
        # Their calendar events go first, while the link to them still exists.
        doomed = [
            row["assessment_id"]
            for column in ("content_id", "source_content_id")
            for row in db.table("assessments").select("assessment_id").eq("module_id", module_id).eq(column, content_id).execute().data
        ]
        schedule_routes.remove_assessment_events(g.user_id, doomed)
        db.table("assessments").delete().eq("module_id", module_id).eq("content_id", content_id).execute()
        db.table("assessments").delete().eq("module_id", module_id).eq("source_content_id", content_id).execute()
        db.table("ingestions").delete().eq("content_id", content_id).execute()
        db.table("module_contents").delete().eq("content_id", content_id).execute()
    except Exception:
        current_app.logger.exception("Could not delete content %s", content_id)
        return _error("Unable to delete the file. Please try again.", 502)
    # Calendar markers for the assessments that just went.
    calendar = schedule_routes.sync_milestones(g.user_id, [module_id])
    return jsonify({"deleted": content_id, "calendar": calendar})


@bp.put("/api/classrooms/<module_id>/outcomes")
@require_auth
def replace_outcomes(module_id: str):
    """{outcomes: [{outcome_id?, text, completed}]} -> {outcomes}.

    The list is the whole checklist in display order: rows with an
    outcome_id are updated, rows without one are inserted, and rows the
    list no longer contains are deleted."""
    body = request.get_json(silent=True) or {}
    items = body.get("outcomes")
    if not isinstance(items, list) or len(items) > MAX_OUTCOMES:
        return _error(f"outcomes must be a list of at most {MAX_OUTCOMES} items.", 400)
    wanted: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            return _error("Each outcome needs text and completed.", 400)
        text = str(item.get("text") or "").strip()[:MAX_OUTCOME_CHARS]
        if not text:
            continue
        status = str(item.get("status") or "").strip().lower()
        if status not in ("pending", "confirmed", "dismissed"):
            status = ""
        wanted.append(
            {
                "outcome_id": item.get("outcome_id") or None,
                "text": text,
                "completed": bool(item.get("completed")),
                "status": status,
            }
        )
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        supabase = get_supabase_admin()
        existing = {
            r["outcome_id"]: r
            for r in supabase.table("learning_outcomes").select(OUTCOME_COLUMNS).eq("module_id", module_id).execute().data
        }
        keep: set[str] = set()
        inserts: list[dict] = []
        for position, item in enumerate(wanted, start=1):
            oid = item["outcome_id"]
            if oid in existing:
                keep.add(oid)
                current = existing[oid]
                patch = {"position": position, "outcome_text": item["text"], "completed": item["completed"]}
                # An AI suggestion the student kept and edited is one they have
                # accepted; otherwise the row's own status stands.
                if item["status"]:
                    patch["status"] = item["status"]
                if any(current.get(k) != v for k, v in patch.items()):
                    supabase.table("learning_outcomes").update(patch).eq("outcome_id", oid).execute()
            else:
                inserts.append(
                    {
                        "module_id": module_id,
                        "position": position,
                        "outcome_text": item["text"],
                        "completed": item["completed"],
                        "status": item["status"] or "confirmed",
                        "source": "user",
                    }
                )
        # A dismissed suggestion is kept as a tombstone, not deleted: it is what
        # stops the next extraction from suggesting the same outcome again.
        # An empty list is "Clear all": a fresh start, so the tombstones go too
        # and the next re-extraction reads every outcome afresh.
        gone = [oid for oid in existing if oid not in keep]
        dismissed = [oid for oid in gone if wanted and (existing[oid].get("source") or "user") == "ai"]
        removed = [oid for oid in gone if oid not in dismissed]
        if dismissed:
            supabase.table("learning_outcomes").update({"status": "dismissed"}).in_(
                "outcome_id", dismissed
            ).execute()
        if removed:
            supabase.table("learning_outcomes").delete().in_("outcome_id", removed).execute()
        if inserts:
            supabase.table("learning_outcomes").insert(inserts).execute()
        rows = (
            supabase.table("learning_outcomes")
            .select(OUTCOME_COLUMNS)
            .eq("module_id", module_id)
            .neq("status", "dismissed")
            .order("position")
            .order("created_at")
            .execute()
            .data
        )
    except Exception:
        current_app.logger.exception("Could not save outcomes for classroom %s", module_id)
        return _error("Unable to save your outcomes. Please try again.", 502)
    return _no_store({"outcomes": [_outcome(r) for r in rows]})


def _question_rows(
    module_id: str, content_id: str | None, deck: dict, teaching_week: int | None = None
) -> tuple[list[dict], str | None]:
    """The frontend's Deck -> questions rows. Returns (rows, error).

    teaching_week comes from the upload the deck was built from, so mastery can
    later be attributed to a week rather than only to the module."""
    rows: list[dict] = []
    # Every row carries every column: in a bulk insert PostgREST sends null,
    # not the column default, for keys some rows leave out.
    base = {
        "module_id": module_id,
        "content_id": content_id,
        "teaching_week": teaching_week,
        "source": "ai",
        "options": [],
        "explanation": None,
        "keywords": [],
    }

    def items(key: str) -> list | None:
        value = deck.get(key) or []
        if not isinstance(value, list) or len(value) > MAX_QUESTIONS_PER_KIND:
            return None
        return [v for v in value if isinstance(v, dict)]

    mcq, fc, sa = items("mcq"), items("fc"), items("sa")
    if mcq is None or fc is None or sa is None:
        return [], f"mcq, fc and sa must be lists of at most {MAX_QUESTIONS_PER_KIND} items."
    def week_of(item: dict) -> int | None:
        # The item's own week (tagged against the plan) beats the upload's.
        w = item.get("week")
        return int(w) if isinstance(w, (int, float)) and 1 <= int(w) <= 13 else teaching_week

    for q in mcq:
        prompt = str(q.get("q") or "").strip()
        options = [str(o) for o in (q.get("o") or []) if str(o).strip()]
        try:
            answer = int(q.get("a", 0))
        except (TypeError, ValueError):
            answer = 0
        if not prompt or len(options) < 2 or not 0 <= answer < len(options):
            continue
        rows.append({**base, "teaching_week": week_of(q), "kind": "mcq", "prompt": prompt, "options": options, "answer": str(answer), "explanation": str(q.get("ex") or "") or None})
    for c in fc:
        prompt, answer = str(c.get("q") or "").strip(), str(c.get("a") or "").strip()
        if prompt and answer:
            rows.append({**base, "teaching_week": week_of(c), "kind": "flashcard", "prompt": prompt, "answer": answer})
    for s in sa:
        prompt = str(s.get("q") or "").strip()
        if not prompt:
            continue
        keys = [str(k) for k in (s.get("keys") or []) if str(k).strip()]
        rows.append({**base, "teaching_week": week_of(s), "kind": "short_answer", "prompt": prompt, "answer": str(s.get("model") or ""), "keywords": keys})
    return rows, None


@bp.put("/api/classrooms/<module_id>/deck")
@require_auth
def replace_deck(module_id: str):
    """{content_id?, mcq, fc, sa, topics} -> {deck}: store a synthesised deck.

    Questions are kept per upload: the ones previously generated from the
    same content_id (or from no upload, when it is null) are replaced, and
    the response is the whole classroom's deck across all its uploads."""
    body = request.get_json(silent=True) or {}
    content_id = str(body.get("content_id") or "").strip() or None
    raw_topics = [str(t).strip() for t in (body.get("topics") or [])]
    raw_weeks = body.get("topic_weeks") or []
    pairs = [
        (t, int(w) if isinstance(w, (int, float)) and 1 <= int(w) <= 13 else None)
        for t, w in zip(raw_topics, list(raw_weeks) + [None] * len(raw_topics))
        if t
    ][:MAX_TOPICS]
    topics = [t for t, _ in pairs]
    topic_weeks = [w for _, w in pairs]
    try:
        if ingest.user_module(g.user_id, module_id) is None:
            return _error("That module is not yours.", 404)
        supabase = get_supabase_admin()
        teaching_week = None
        if content_id:
            owned = (
                supabase.table("module_contents")
                .select("content_id, week_number")
                .eq("content_id", content_id)
                .eq("module_id", module_id)
                .limit(1)
                .execute()
                .data
            )
            if not owned:
                return _error("That upload is not in this module.", 404)
            # Null until something tags the upload with a week; harmless now,
            # and it means mastery is week-attributed as soon as that lands.
            week = owned[0]["week_number"] if isinstance(owned[0], dict) else None
            teaching_week = int(week) if isinstance(week, (int, float)) else None
        rows, error = _question_rows(module_id, content_id, body, teaching_week)
        if error:
            return _error(error, 400)
        if not rows:
            return _error("The deck has no usable questions.", 400)
        delete = supabase.table("questions").delete().eq("module_id", module_id).eq("source", "ai")
        delete = delete.eq("content_id", content_id) if content_id else delete.is_("content_id", "null")
        delete.execute()
        supabase.table("questions").insert(rows).execute()
        if content_id:
            supabase.table("module_contents").update({"topics": topics, "topic_weeks": topic_weeks}).eq("content_id", content_id).execute()
        _, contents, questions = _load([module_id])
        deck = _deck(questions.get(module_id, []), contents.get(module_id, []))
        # Topics for a deck with no upload behind it would otherwise be lost.
        if deck and not deck["topics"]:
            deck["topics"] = topics
    except Exception:
        current_app.logger.exception("Could not save the deck for classroom %s", module_id)
        return _error("Unable to save the deck. Please try again.", 502)
    return _no_store({"deck": deck})
