"""The school's academic calendar: which dates are Week 1, Recess Week, exams.

NTU publishes one academic calendar a year. It does not list every week; it
lists periods ("Teaching Weeks 1-7: 11 Aug - 26 Sep", "Recess Week: 29 Sep -
3 Oct"). gemini.extract_academic_calendar transcribes those periods as written
and this module does the arithmetic: each period is cut into 7-day weeks,
numbered, and checked. Keeping the date maths out of the model means a
misread shows up as a warning here rather than as a quietly wrong week.

The other half is placing a course's assessments. A course outline says
"Week 7" far more often than it gives a date, so an assessment resolves to
the dates of its week (or weeks, for "Week 10-13") until the student pins the
exact day.

Everything here is pure: no Flask, no Supabase. routes/academic_calendar.py
does the reading and writing.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

WEEK_TYPES = ("orientation", "teaching", "recess", "revision", "exam")
TEACHING_WEEKS = 13
# A period longer than this is a misread (or a vacation), not part of term.
MAX_PERIOD_DAYS = 20 * 7
MAX_WEEKS_PER_SEMESTER = 30


def parse_date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def _week_label(week_type: str, teaching_week: int | None, nth: int, of: int) -> str:
    if week_type == "teaching" and teaching_week is not None:
        return f"Week {teaching_week}"
    if week_type == "orientation":
        return "Week 0" if teaching_week == 0 else "Orientation Week"
    name = {"recess": "Recess Week", "revision": "Revision Week", "exam": "Exam Week"}[week_type]
    return f"{name} {nth}" if of > 1 else name


def expand_periods(periods: list[dict]) -> tuple[list[dict], list[str]]:
    """Periods as the calendar states them -> one row per week, plus warnings.

    A period is {label, week_type, first_teaching_week, last_teaching_week,
    start_date, end_date}. Weeks are 7-day slices from the period's start; the
    last slice ends where the period ends.
    """
    warnings: list[str] = []
    weeks: list[dict] = []
    clean = []
    for period in periods:
        start, end = parse_date(period.get("start_date")), parse_date(period.get("end_date"))
        week_type = str(period.get("week_type") or "").strip().lower()
        label = str(period.get("label") or week_type or "period").strip()
        if week_type not in WEEK_TYPES:
            # Vacations and holidays-as-periods are not weeks of term.
            continue
        if not start or not end or end < start:
            warnings.append(f"Skipped '{label}': its dates could not be read.")
            continue
        if (end - start).days + 1 > MAX_PERIOD_DAYS:
            warnings.append(f"Skipped '{label}': {start} to {end} is too long to be one period.")
            continue
        clean.append((start, end, week_type, label, period))
    clean.sort(key=lambda p: p[0])

    for start, end, week_type, label, period in clean:
        count = ((end - start).days // 7) + 1
        first = period.get("first_teaching_week")
        last = period.get("last_teaching_week")
        numbered = isinstance(first, int) and week_type in ("teaching", "orientation")
        # When the week numbers and the dates disagree, the numbers win: "Weeks
        # 1-7" is what students and outlines refer to, and the end date is the
        # likelier misread. The weeks then run a full seven days each.
        trust_end = True
        if numbered and isinstance(last, int) and last >= first:
            stated = last - first + 1
            if stated != count:
                warnings.append(
                    f"'{label}' names {stated} week(s) but {start} to {end} is {count}; "
                    f"numbered {stated} week(s) from {start}."
                )
                count, trust_end = stated, False
        for i in range(count):
            week_start = start + timedelta(days=7 * i)
            week_end = week_start + timedelta(days=6)
            if trust_end:
                week_end = min(week_end, end)
            teaching_week = first + i if numbered else None
            if teaching_week is not None and not 0 <= teaching_week <= TEACHING_WEEKS:
                warnings.append(f"Skipped week {teaching_week} in '{label}': teaching weeks run 0-{TEACHING_WEEKS}.")
                continue
            weeks.append(
                {
                    "week_type": week_type,
                    "teaching_week": teaching_week,
                    "label": _week_label(week_type, teaching_week, i + 1, count),
                    "start_date": week_start,
                    "end_date": week_end,
                }
            )

    weeks.sort(key=lambda w: w["start_date"])
    deduped: list[dict] = []
    seen_numbers: set[int] = set()
    for week in weeks:
        if deduped and week["start_date"] <= deduped[-1]["end_date"]:
            warnings.append(
                f"{week['label']} ({week['start_date']}) overlaps {deduped[-1]['label']}; kept the earlier one."
            )
            continue
        number = week["teaching_week"]
        if number is not None:
            if number in seen_numbers:
                warnings.append(f"Week {number} appears twice; kept the first.")
                continue
            seen_numbers.add(number)
        deduped.append(week)
    deduped = deduped[:MAX_WEEKS_PER_SEMESTER]
    for position, week in enumerate(deduped, start=1):
        week["position"] = position

    missing = [n for n in range(1, TEACHING_WEEKS + 1) if n not in seen_numbers]
    if deduped and missing:
        warnings.append("No dates for teaching week(s) " + ", ".join(map(str, missing)) + ".")
    return deduped, warnings


def clean_calendar(raw: dict) -> tuple[list[dict], list[str]]:
    """The model's reading of a calendar -> semesters ready to store.

    Each semester comes back as {name, academic_year, institution, start_date,
    end_date, weeks, holidays}. Holidays are filed under the semester whose
    dates cover them; ones in the vacation are dropped.
    """
    warnings: list[str] = []
    institution = str(raw.get("institution") or "NTU").strip()[:80] or "NTU"
    academic_year = str(raw.get("academic_year") or "").strip()[:20]
    if not academic_year:
        warnings.append("The academic year could not be read; set it before saving.")

    semesters = []
    names: set[str] = set()
    for item in raw.get("semesters") or []:
        name = str(item.get("name") or "").strip()[:80]
        if not name or name.lower() in names:
            continue
        weeks, week_warnings = expand_periods(item.get("periods") or [])
        warnings.extend(f"{name}: {w}" for w in week_warnings)
        if not weeks:
            warnings.append(f"{name}: no term weeks could be read, so it was left out.")
            continue
        names.add(name.lower())
        semesters.append(
            {
                "institution": institution,
                "academic_year": academic_year,
                "name": name,
                "start_date": weeks[0]["start_date"],
                "end_date": weeks[-1]["end_date"],
                "weeks": weeks,
                "holidays": [],
            }
        )

    for holiday in raw.get("holidays") or []:
        day = parse_date(holiday.get("date"))
        name = str(holiday.get("name") or "").strip()[:120]
        if not day or not name:
            continue
        for semester in semesters:
            if semester["start_date"] <= day <= semester["end_date"]:
                if not any(h["date"] == day and h["name"] == name for h in semester["holidays"]):
                    semester["holidays"].append({"name": name, "date": day})
                break
    for semester in semesters:
        semester["holidays"].sort(key=lambda h: h["date"])
    return semesters, warnings


_ROMAN = {"i": 1, "ii": 2, "iii": 3}


def short_name(academic_year: str, name: str) -> str:
    """'2026/2027', 'Semester 1' -> 'AY26/27 S1': what students call it."""
    years = re.findall(r"\d{2,4}", academic_year or "")
    year = f"AY{years[0][-2:]}/{years[1][-2:]}" if len(years) >= 2 else (academic_year or "").strip()
    words = (name or "").strip().lower().split()
    number = next((w for w in reversed(words) if w.isdigit() or w in _ROMAN), None)
    n = (_ROMAN.get(number) or number) if number else ""
    if words[:1] == ["semester"] and n:
        term = f"S{n}"
    elif words[:2] == ["special", "term"]:
        term = f"ST{n}"
    else:
        term = (name or "").strip()
    return f"{year} {term}".strip()


def pick_semester(semesters: list[dict], today: date) -> dict | None:
    """The semester in session today; else the next to start; else the last to end."""
    dated = [s for s in semesters if parse_date(s.get("start_date")) and parse_date(s.get("end_date"))]
    current = [s for s in dated if parse_date(s["start_date"]) <= today <= parse_date(s["end_date"])]
    if current:
        return min(current, key=lambda s: parse_date(s["start_date"]))
    upcoming = [s for s in dated if parse_date(s["start_date"]) > today]
    if upcoming:
        return min(upcoming, key=lambda s: parse_date(s["start_date"]))
    return max(dated, key=lambda s: parse_date(s["end_date"]), default=None)


def _teaching_week(weeks: list[dict], number: int | None) -> dict | None:
    if number is None:
        return None
    return next((w for w in weeks if w.get("teaching_week") == number and w.get("week_type") == "teaching"), None)


def resolve_assessment(assessment: dict, weeks: list[dict]) -> dict:
    """When an assessment falls, as {start_date, end_date, precision, when}.

    precision says how sure the calendar is:
      day          the student (or the outline) gave the date
      week / weeks the outline gave a week or a range; the dates are that week's
      exam_period  a final with no week falls in the semester's exam weeks
      unscheduled  nothing to go on, or no academic calendar to map the week to
    """
    first, last = assessment.get("teaching_week"), assessment.get("teaching_week_end")
    due = parse_date(assessment.get("due_date"))
    week_text = None
    if first is not None:
        week_text = f"Week {first}" if last in (None, first) else f"Week {first}-{last}"

    if due:
        return {"start_date": due, "end_date": due, "precision": "day", "when": week_text}

    start_week = _teaching_week(weeks, first)
    if start_week:
        end_week = _teaching_week(weeks, last) if last not in (None, first) else start_week
        if end_week and end_week["end_date"] >= start_week["start_date"]:
            return {
                "start_date": start_week["start_date"],
                "end_date": end_week["end_date"],
                "precision": "week" if end_week is start_week else "weeks",
                "when": week_text,
            }

    if first is None and assessment.get("kind") == "final":
        exams = [w for w in weeks if w.get("week_type") == "exam"]
        if exams:
            return {
                "start_date": exams[0]["start_date"],
                "end_date": exams[-1]["end_date"],
                "precision": "exam_period",
                "when": "Exam period",
            }

    return {"start_date": None, "end_date": None, "precision": "unscheduled", "when": week_text}


def to_json(value):
    """Dates -> ISO strings, recursively, for jsonify."""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: to_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_json(v) for v in value]
    return value
