"""Week progress: which teaching weeks' quizzes a student has done, and which are late.

Each week also carries its best quiz grade (best_quizzes): the highest score
of the finished quizzes on that week alone, which the Progress tab shows.

One place that answers, for every week of a module:

  quiz    has the week's quiz been done well?
  behind  should it have been done by now?

The Evaluation week picker, the module's tracker and the weekly to-dos all
read this, so a tick means the same thing everywhere.

It is the quiz's record only. Teach-back is not tracked week by week: there
the AI student decides what to bring back (routes/protege.py), so there is no
list for the student to work through.

"Done well" is the quiz on its own, not topic_mastery, which blends in
teach-back. It is taken from the latest answer to each of the week's
multiple-choice questions (migrations/20261013000000_week_progress.sql), so
retrying the ones you got wrong is what moves it, and re-making a deck starts
the week afresh.
"""

from __future__ import annotations

from datetime import date

import schedule
from routes.evaluation import MASTERY_THRESHOLD
from supabase_client import get_supabase_admin

# A week's quiz only counts once this many of its questions were answered
# (all of them, when the week has fewer), so one lucky answer is not a pass.
QUIZ_MIN_QUESTIONS = 5
WEEKS = range(1, schedule.TEACHING_WEEKS + 1)


def quiz_status(total: int, attempted: int, score: float | None) -> dict:
    """{attempted, score, passed} for one week with `total` questions."""
    needed = min(QUIZ_MIN_QUESTIONS, total)
    passed = total > 0 and attempted >= needed and score is not None and score >= MASTERY_THRESHOLD
    return {"attempted": attempted, "score": score, "passed": passed}


def build(
    module_id: str,
    start_date: date | None,
    questions: dict[int, int],
    quiz: dict[int, tuple[int, float | None]],
    titles: dict[int, str],
    today: date,
    best: dict[int, dict] | None = None,
) -> dict:
    """One module's thirteen weeks. Pure: everything it needs is passed in.

    `best` is each week's highest quiz grade ({score, attempts}), from
    best_quizzes; a week with none has null."""
    due = schedule.teaching_weeks_before(start_date, today)
    weeks = []
    behind: list[int] = []
    for week in WEEKS:
        total = questions.get(week, 0)
        attempted, score = quiz.get(week, (0, None))
        quiz_state = quiz_status(total, attempted, score)
        late = due is not None and total > 0 and week <= due and not quiz_state["passed"]
        if late:
            behind.append(week)
        weeks.append(
            {
                "week": week,
                "title": titles.get(week) or "",
                "questions": total,
                "quiz": quiz_state,
                "best": (best or {}).get(week),
                "behind": late,
            }
        )
    return {
        "module_id": module_id,
        "semester_start": start_date.isoformat() if start_date else None,
        "current_week": schedule.teaching_week_on(start_date, today),
        "weeks_due": due,
        "weeks": weeks,
        "behind": behind,
        "thresholds": {"quiz_pass": MASTERY_THRESHOLD, "quiz_min": QUIZ_MIN_QUESTIONS},
    }


def _start_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def best_quizzes(sessions: list[dict]) -> dict[int, dict]:
    """{week: {score, attempts}}: the highest grade of the finished quizzes
    on that one week. A quiz across several weeks has one grade for all of
    them, not one per week, so it is left out."""
    out: dict[int, dict] = {}
    for s in sessions:
        week, total = s.get("week_from"), int(s.get("total") or 0)
        if not week or s.get("week_to") not in (None, week) or total < 1:
            continue
        score = round(int(s.get("correct") or 0) / total, 2)
        mine = out.setdefault(week, {"score": score, "attempts": 0})
        mine["score"] = max(mine["score"], score)
        mine["attempts"] += 1
    return out


def load(user_id: str, modules: dict, workspaces: dict, today: date) -> dict[str, dict]:
    """{module_id: build(...)} for the given modules, in three queries.

    `modules` and `workspaces` are routes.schedule._modules' two dicts, so the
    caller has already scoped them to the student.
    """
    ids = list(modules)
    if not ids:
        return {}
    supabase = get_supabase_admin()
    question_rows = (
        supabase.table("module_week_questions").select("module_id, teaching_week, mcq").in_("module_id", ids).execute().data
    )
    quiz_rows = (
        supabase.table("user_week_quiz")
        .select("module_id, teaching_week, attempted, score")
        .eq("user_id", user_id)
        .in_("module_id", ids)
        .execute()
        .data
    )
    week_rows = (
        supabase.table("module_weeks").select("module_id, teaching_week, lecture_topic").in_("module_id", ids).execute().data
    )
    session_rows = (
        supabase.table("quiz_sessions")
        .select("module_id, week_from, week_to, total, correct")
        .eq("user_id", user_id)
        .in_("module_id", ids)
        .execute()
        .data
    )

    out = {}
    for module_id, module in modules.items():
        start = _start_date(workspaces.get(module["workspace_id"], {}).get("start_date"))
        out[module_id] = build(
            module_id,
            start,
            {r["teaching_week"]: int(r["mcq"]) for r in question_rows if r["module_id"] == module_id},
            {
                r["teaching_week"]: (int(r["attempted"]), float(r["score"]) if r.get("score") is not None else None)
                for r in quiz_rows
                if r["module_id"] == module_id
            },
            {r["teaching_week"]: r.get("lecture_topic") or "" for r in week_rows if r["module_id"] == module_id},
            today,
            best_quizzes([r for r in session_rows if r["module_id"] == module_id]),
        )
    return out
