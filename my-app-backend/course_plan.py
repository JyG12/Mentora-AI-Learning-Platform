"""What AI reads off an upload, written into the course plan.

    course_outline          -> gemini.extract_course_plan -> module_weeks + assessments
                                                           -> learning_outcomes (pending)
    lecture_notes, tutorial -> gemini.analyse_upload      -> module_contents.summary, week_number
    quiz, midterm, final                                     (+ question_types, question_trends
                                                              for tutorials and papers)
                                                           -> module_weeks.lecture_content_id /
                                                              tutorial_content_id for that week

Called from the upload route right after ingest.ingest_document, and from
POST /api/classrooms/<id>/plan/extract to re-read an outline. Both are best
effort from the caller's side: the upload is already stored, so a failure here
is reported, never raised through the upload.

Everything AI writes arrives unconfirmed and never overwrites a row the student
has confirmed. Schema: migrations/20260923000000_course_plan.sql.
"""

from __future__ import annotations

import logging
import re

import gemini
from supabase_client import get_supabase_admin

log = logging.getLogger(__name__)

TEACHING_WEEKS = 13
MAX_NAME = 200
MAX_TOPIC = 500
MAX_SUMMARY = 2000
MAX_TRENDS = 1000
MAX_FORMAT = 300
MAX_QUESTION_TYPES = 10
MAX_ASSESSMENTS = 40
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Enough of a document to read a plan or summary from without paying for the whole file.
SOURCE_CHARS = 60_000

# Which module_weeks column an upload of each type is linked through. Past
# papers have no column there: they are joined to the plan by week_number.
WEEK_LINK_COLUMNS = {"lecture_notes": "lecture_content_id", "tutorial": "tutorial_content_id"}
ANALYSED_TYPES = {"lecture_notes", "tutorial", "quiz", "midterm", "final"}


def valid_week(value) -> int | None:
    """A teaching week 1-13, or None. bool is an int in Python; it is not a week."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 1 <= value <= TEACHING_WEEKS else None


def valid_weight(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # The column is numeric(5,2): two decimal places, e.g. 33.33.
    return round(float(value), 2) if 0 <= value <= 100 else None


def valid_kind(value) -> str:
    kind = str(value or "other").strip().lower()
    return kind if kind in gemini.ASSESSMENT_KINDS else "other"


# -- the syllabus ----------------------------------------------------------


def build_from_outline(module_id: str, content_id: str, text: str) -> dict:
    """Read a course outline into the module's plan.

    Returns {weeks, assessments, outcomes_added, module_code}: how many rows
    were written. Raises gemini.GeminiError / GeminiNotConfigured when the AI
    cannot read it, and the database error when the plan cannot be saved.
    """
    plan = gemini.extract_course_plan(text[:SOURCE_CHARS])
    return save_plan(module_id, content_id, plan)


def save_plan(module_id: str, source_id: str | None, plan: dict) -> dict:
    """Write an extracted plan. Rows the student has confirmed are left alone,
    so re-reading an outline never undoes their corrections."""
    supabase = get_supabase_admin()
    confirmed_weeks = {
        w["teaching_week"]
        for w in supabase.table("module_weeks")
        .select("teaching_week, confirmed")
        .eq("module_id", module_id)
        .execute()
        .data
        if w.get("confirmed")
    }
    rows = []
    seen: set[int] = set()
    for week in plan.get("weeks") or []:
        # Checked here as well as in gemini.extract_course_plan: this is the
        # code that writes the row, so it does not get to assume its caller
        # sanitised anything. A bad week would fail the whole upsert.
        number = valid_week(week.get("teaching_week"))
        if number is None or number in seen or number in confirmed_weeks:
            continue
        seen.add(number)
        rows.append(
            {
                "module_id": module_id,
                "teaching_week": number,
                "lecture_topic": (week.get("lecture_topic") or "").strip()[:MAX_TOPIC] or None,
                "tutorial_topic": (week.get("tutorial_topic") or "").strip()[:MAX_TOPIC] or None,
                "source_content_id": source_id,
                "confirmed": False,
            }
        )
    # Only the columns above are sent, so an upsert keeps the lecture and
    # tutorial links an earlier upload put on the row.
    if rows:
        supabase.table("module_weeks").upsert(rows, on_conflict="module_id,teaching_week").execute()

    # Assessments have no natural key, so a re-extraction replaces the
    # unconfirmed ones rather than duplicating them.
    supabase.table("assessments").delete().eq("module_id", module_id).eq("confirmed", False).execute()
    confirmed_names = {
        a["name"].strip().lower()
        for a in supabase.table("assessments").select("name").eq("module_id", module_id).execute().data
    }
    new_assessments = []
    for item in (plan.get("assessments") or [])[:MAX_ASSESSMENTS]:
        name = (item.get("name") or "").strip()[:MAX_NAME]
        if not name or name.lower() in confirmed_names:
            continue
        due = str(item.get("due_date") or "").strip() or None
        new_assessments.append(
            {
                "module_id": module_id,
                "name": name,
                "kind": valid_kind(item.get("kind")),
                "teaching_week": valid_week(item.get("teaching_week")),
                "due_date": due if due and ISO_DATE.match(due) else None,
                "weight_percent": valid_weight(item.get("weight_percent")),
                "format": (item.get("format") or "").strip()[:MAX_FORMAT] or None,
                "source_content_id": source_id,
                "confirmed": False,
            }
        )
    if new_assessments:
        supabase.table("assessments").insert(new_assessments).execute()

    return {
        "weeks": len(rows),
        "assessments": len(new_assessments),
        "outcomes_added": add_outcomes(module_id, source_id, plan.get("outcomes") or []),
        "module_code": plan.get("module_code") or "",
    }


def add_outcomes(module_id: str, source_id: str | None, outcomes: list[str]) -> int:
    """Append the outline's learning outcomes the classroom does not have yet.

    They are accepted as they arrive (status='confirmed') and marked
    source='ai', so one the student drops becomes a dismissed tombstone and is
    not suggested again. Existing outcomes are never touched.

    Each keeps what the AI wrote (ai_text) and which prompt wrote it
    (prompt_version), which is how outcome_accuracy.py tells a kept outcome
    from a reworded one and compares one prompt with the next.
    """
    supabase = get_supabase_admin()
    rows = (
        supabase.table("learning_outcomes")
        .select("outcome_text, position")
        .eq("module_id", module_id)
        .execute()
        .data
    )
    have = {(r["outcome_text"] or "").strip().lower() for r in rows}
    position = max((r["position"] or 0) for r in rows) if rows else 0
    fresh = []
    for text in outcomes:
        text = text.strip()[:MAX_TOPIC]
        if not text or text.lower() in have:
            continue
        have.add(text.lower())
        position += 1
        fresh.append(
            {
                "module_id": module_id,
                "content_id": source_id,
                "position": position,
                "outcome_text": text,
                "completed": False,
                "status": "confirmed",
                "source": "ai",
                "ai_text": text,
                "prompt_version": gemini.plan_prompt_version(),
            }
        )
    if fresh:
        try:
            supabase.table("learning_outcomes").insert(fresh).execute()
        except Exception:  # noqa: BLE001
            # Before 20261011000400_outcome_accuracy.sql the two columns do not
            # exist; saving the outcomes matters more than measuring them.
            log.warning("Saving outcomes without ai_text/prompt_version; run the outcome accuracy migration")
            plain = [{k: v for k, v in row.items() if k not in ("ai_text", "prompt_version")} for row in fresh]
            supabase.table("learning_outcomes").insert(plain).execute()
    return len(fresh)


def merge_assessments(module_id: str, source_id: str | None, items: list[dict]) -> int:
    """Add assessments a lecture or briefing announces, without disturbing the
    plan: a name already present (any case) is left alone, and nothing is
    deleted. Everything added is unconfirmed. Returns how many were added."""
    if not items:
        return 0
    supabase = get_supabase_admin()
    have = {
        (a["name"] or "").strip().lower()
        for a in supabase.table("assessments").select("name").eq("module_id", module_id).execute().data
    }
    rows = []
    for item in items[:MAX_ASSESSMENTS]:
        name = (item.get("name") or "").strip()[:MAX_NAME]
        if not name or name.lower() in have:
            continue
        have.add(name.lower())
        due = str(item.get("due_date") or "").strip() or None
        rows.append(
            {
                "module_id": module_id,
                "name": name,
                "kind": valid_kind(item.get("kind")),
                "teaching_week": valid_week(item.get("teaching_week")),
                "due_date": due if due and ISO_DATE.match(due) else None,
                "weight_percent": valid_weight(item.get("weight_percent")),
                "format": (item.get("format") or "").strip()[:MAX_FORMAT] or None,
                "source_content_id": source_id,
                "confirmed": False,
            }
        )
    if rows:
        supabase.table("assessments").insert(rows).execute()
    return len(rows)


# -- every other upload ----------------------------------------------------


def _plan_topics(module_id: str) -> list[dict]:
    """The module's weekly topics, so the AI can match an upload to its week."""
    return (
        get_supabase_admin()
        .table("module_weeks")
        .select("teaching_week, lecture_topic, tutorial_topic")
        .eq("module_id", module_id)
        .order("teaching_week")
        .execute()
        .data
    )


def analyse_upload(
    module_id: str,
    content_id: str,
    content_type: str,
    filename: str,
    text: str,
    filename_week: int | None,
    filename_week_to: int | None = None,
) -> dict:
    """Summarise a lecture, tutorial or past paper, place it in a week, and
    link it to that week's module_weeks row.

    A "Week N" in the filename (ingest.infer_filing) is what the student
    wrote, so it wins over the AI's guess; the AI fills the week only when the
    filename does not say. Either way week_confirmed stays false until the
    student agrees.

    Returns {summary, week_number, question_types, question_trends, linked_week,
    assessments_added}. A lecture that announces the module's assessments adds
    them to the plan (merge_assessments).
    """
    topics = _plan_topics(module_id)
    analysis = gemini.analyse_upload(text[:SOURCE_CHARS], content_type, filename, topics)
    week = filename_week or valid_week(analysis.get("teaching_week"))
    week_to = filename_week_to if filename_week else valid_week(analysis.get("teaching_week_to"))
    # Lecture notes are matched to the plan page by page, which reads the whole
    # file; the analysis above only sees its opening. The filename still wins.
    spans = []
    if content_type == "lecture_notes" and not filename_week:
        try:
            spans = gemini.map_pages_to_weeks(text, topics)
        except gemini.GeminiError as err:
            log.warning("could not match %s to its weeks: %s", filename, err)
    if spans:
        week, week_to = spans[0]["week"], spans[-1]["week"]
    if week_to is not None and (week is None or week_to <= week):
        week_to = None
    asks_questions = content_type != "lecture_notes"
    question_types = []
    if asks_questions:
        for label in analysis.get("question_types") or []:
            label = str(label).strip()[:80]
            if label and label.lower() not in (q.lower() for q in question_types):
                question_types.append(label)
        question_types = question_types[:MAX_QUESTION_TYPES]
    fields = {
        "summary": (analysis.get("summary") or "").strip()[:MAX_SUMMARY] or None,
        "week_number": week,
        "week_to": week_to,
        "question_types": question_types,
        "question_trends": ((analysis.get("question_trends") or "").strip()[:MAX_TRENDS] or None)
        if asks_questions
        else None,
    }
    supabase = get_supabase_admin()
    supabase.table("module_contents").update(fields).eq("content_id", content_id).execute()

    # The newest upload for a week is the one the plan points at. Sending only
    # the link column keeps the row's topics and confirmation, and creates the
    # row when no outline has been read yet.
    link_column = WEEK_LINK_COLUMNS.get(content_type)
    linked_week = None
    if link_column and week is not None:
        supabase.table("module_weeks").upsert(
            {"module_id": module_id, "teaching_week": week, link_column: content_id},
            on_conflict="module_id,teaching_week",
        ).execute()
        linked_week = week
    added = merge_assessments(module_id, content_id, analysis.get("assessments") or [])
    return {**fields, "linked_week": linked_week, "assessments_added": added}
