"""The study planner: turn assessments and mastery into revision blocks.

The charter's "adaptive scheduling engine". Two inputs decide what a student
should revise next:

  * what is coming up: the plan's assessments (routes/plan.py), weighted by
    how soon they fall and how much they count;
  * what is weak: topic_mastery (routes/evaluation.py), which blends quiz
    attempts with Protege teach-back, so a forgotten week 2 topic surfaces
    ahead of a fresh week 7 one.

Both are scored into one queue across every module the student has, and one
revision block is placed on each day of the window, in the first free slot
between the day's start and end hours that nothing on the calendar already
occupies. Google events are in calendar_events too (google_sync.py), so a
lecture or a part-time shift synced from Google is avoided like any other.

The visible schedule stays simple: one block a day, same length, same kind of
slot. What changes underneath is which topic the block carries. Regenerating
replaces the future blocks this planner wrote (tagged in `description`) and
leaves everything the student or Google put on the calendar untouched.

Pure functions here; routes/schedule.py does the database work.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

# Written into every event this planner creates, so a later run can tell its
# own blocks from the student's events and replace only those.
PLAN_TAG = "[protege-plan]"

TEACHING_WEEKS = 13
# Position of the recess week: week 8 starts one calendar week later than
# week 7 ends (migrations/20260902000002_semester_week_structure.sql).
RECESS_AFTER_WEEK = 7

DEFAULT_DAYS = 14
DEFAULT_BLOCK_MINUTES = 60
DEFAULT_DAY_START = 9
DEFAULT_DAY_END = 21
# The planner's slot search moves in these steps.
SLOT_STEP_MINUTES = 30

# A mastery row that has never been scored counts as half known: more urgent
# than something mastered, less than something answered wrong.
UNSCORED_MASTERY = 0.5
# After a topic is picked its score is scaled down, so the next day goes to a
# different topic rather than the same one fourteen days running.
PICK_DECAY = 0.45
# Only assessments this far ahead pull revision towards them.
URGENCY_HORIZON_DAYS = 28


def week_due_date(start_date: date | None, teaching_week: int | None) -> date | None:
    """The Friday of a teaching week, given the Monday of week 1.

    Used when the outline gave an assessment a week but no date. Null without
    a semester start, which the student sets on the workspace.
    """
    if start_date is None or teaching_week is None or not 1 <= teaching_week <= TEACHING_WEEKS:
        return None
    offset_weeks = teaching_week - 1 + (1 if teaching_week > RECESS_AFTER_WEEK else 0)
    return start_date + timedelta(weeks=offset_weeks, days=4)


def teaching_week_on(start_date: date | None, day: date) -> int | None:
    """Which teaching week a day falls in, given the Monday of week 1: the
    inverse of week_due_date. Null before week 1, after week 13, in recess
    week, or without a semester start."""
    if start_date is None or day < start_date:
        return None
    week = (day - start_date).days // 7 + 1
    if week == RECESS_AFTER_WEEK + 1:
        return None
    if week > RECESS_AFTER_WEEK:
        week -= 1
    return week if week <= TEACHING_WEEKS else None


def teaching_weeks_before(start_date: date | None, day: date) -> int | None:
    """How many teaching weeks had finished before the week `day` is in: 0
    until week 2 starts, 7 all through recess, 13 once term is over. Null
    without a semester start. Those are the weeks a student should have done
    by now."""
    if start_date is None:
        return None
    if day < start_date:
        return 0
    calendar_week = (day - start_date).days // 7 + 1
    done = calendar_week - 1 - (1 if calendar_week > RECESS_AFTER_WEEK + 1 else 0)
    return max(0, min(TEACHING_WEEKS, done))


def _local(instant: datetime, tz_offset_minutes: int) -> datetime:
    """UTC -> the student's wall clock, as a naive datetime."""
    return (instant.astimezone(timezone.utc) + timedelta(minutes=tz_offset_minutes)).replace(tzinfo=None)


def _utc(local: datetime, tz_offset_minutes: int) -> datetime:
    return (local - timedelta(minutes=tz_offset_minutes)).replace(tzinfo=timezone.utc)


def _overlaps(start: datetime, end: datetime, busy: list[tuple[datetime, datetime]]) -> bool:
    return any(s < end and e > start for s, e in busy)


def free_slot(
    day: date,
    busy: list[tuple[datetime, datetime]],
    *,
    block_minutes: int,
    day_start_hour: int,
    day_end_hour: int,
    tz_offset_minutes: int,
    not_before: datetime | None = None,
) -> tuple[datetime, datetime] | None:
    """The first block on `day` (local) that no busy interval touches, in UTC.

    `not_before` (UTC) stops today's block being placed in the past.
    """
    block = timedelta(minutes=block_minutes)
    cursor = datetime.combine(day, time(hour=day_start_hour))
    last_start = datetime.combine(day, time(hour=day_end_hour)) - block
    while cursor <= last_start:
        start = _utc(cursor, tz_offset_minutes)
        end = start + block
        if (not_before is None or start >= not_before) and not _overlaps(start, end, busy):
            return start, end
        cursor += timedelta(minutes=SLOT_STEP_MINUTES)
    return None


def _days_until(due: date | None, today: date) -> int | None:
    if due is None:
        return None
    return (due - today).days


def build_queue(assessments: list[dict], mastery: list[dict], today: date) -> list[dict]:
    """Everything worth revising, scored. Highest score first.

    assessments: [{module_id, module_code, module_name, name, kind, due (date|None), weight_percent}]
    mastery:     [{module_id, module_code, module_name, teaching_week, topic, mastery (0..1|None)}]

    A module with an assessment coming up but no mastery rows yet still gets a
    generic block, so a student who has not taken a quiz is told to start.
    """
    urgency_by_module: dict[str, tuple[float, dict]] = {}
    for item in assessments:
        days = _days_until(item.get("due"), today)
        if days is None or days < 0 or days > URGENCY_HORIZON_DAYS:
            continue
        weight = item.get("weight_percent") or 20.0
        # 40% in 3 days outranks 10% in 3 days, which outranks 40% in 20 days.
        urgency = float(weight) / (days + 1)
        current = urgency_by_module.get(item["module_id"])
        if current is None or urgency > current[0]:
            urgency_by_module[item["module_id"]] = (urgency, item)

    queue: list[dict] = []
    covered: set[str] = set()
    for row in mastery:
        score = row.get("mastery")
        known = UNSCORED_MASTERY if score is None else float(score)
        urgency, assessment = urgency_by_module.get(row["module_id"], (0.0, None))
        queue.append(
            {
                "module_id": row["module_id"],
                "module_code": row["module_code"],
                "module_name": row.get("module_name") or row["module_code"],
                "teaching_week": row.get("teaching_week"),
                "topic": row.get("topic") or (f"Week {row['teaching_week']}" if row.get("teaching_week") else "the module"),
                "mastery": None if score is None else known,
                "assessment": assessment["name"] if assessment else None,
                "score": (1.0 - known) * 10.0 + urgency,
            }
        )
        covered.add(row["module_id"])
    for module_id, (urgency, assessment) in urgency_by_module.items():
        if module_id in covered:
            continue
        queue.append(
            {
                "module_id": module_id,
                "module_code": assessment["module_code"],
                "module_name": assessment.get("module_name") or assessment["module_code"],
                "teaching_week": assessment.get("teaching_week"),
                "topic": f"the material for {assessment['name']}",
                "mastery": None,
                "assessment": assessment["name"],
                "score": (1.0 - UNSCORED_MASTERY) * 10.0 + urgency,
            }
        )
    queue.sort(key=lambda q: (-q["score"], q["module_code"], q["teaching_week"] or 0))
    return queue


def _title(pick: dict) -> str:
    """Short enough to read on a calendar: "EE3101 Week 3". The topics go in
    the description. Without a week, the assessment it prepares for, or just
    the module."""
    code = pick["module_code"]
    if pick.get("teaching_week"):
        return f"{code} Week {pick['teaching_week']}"
    if pick.get("assessment"):
        return f"{code} {pick['assessment']}"[:200]
    return f"{code} revision"


def _description(pick: dict) -> str:
    why = []
    if pick["mastery"] is None:
        why.append("you have not been assessed on this yet")
    elif pick["mastery"] < 0.5:
        why.append(f"mastery is {round(pick['mastery'] * 100)}%, your weakest")
    elif pick["mastery"] < 0.8:
        why.append(f"mastery is {round(pick['mastery'] * 100)}%, not yet secure")
    else:
        why.append(f"a spaced review: mastery was {round(pick['mastery'] * 100)}%")
    if pick["assessment"]:
        why.append(f"{pick['assessment']} is coming up")
    week = f" (week {pick['teaching_week']})" if pick.get("teaching_week") else ""
    # The topics left the title, so they lead here.
    topic = f"Revise {pick['topic']}. " if pick.get("topic") else ""
    reason = "; ".join(why)
    reason = reason[0].upper() + reason[1:]
    return f"{PLAN_TAG} {pick['module_name']}{week}: {topic}{reason}. Take the quiz, then teach it back in Protege."


def plan_revision(
    *,
    assessments: list[dict],
    mastery: list[dict],
    busy: list[tuple[datetime, datetime]],
    now: datetime,
    days: int = DEFAULT_DAYS,
    block_minutes: int = DEFAULT_BLOCK_MINUTES,
    day_start_hour: int = DEFAULT_DAY_START,
    day_end_hour: int = DEFAULT_DAY_END,
    tz_offset_minutes: int = 0,
) -> list[dict]:
    """One revision block per day for the next `days` days.

    Returns calendar_events rows (without user_id): title, description,
    starts_at, ends_at, type, module_id, all_day. Empty when there is nothing
    to revise, never a block with no topic in it.
    """
    today = _local(now, tz_offset_minutes).date()
    queue = build_queue(assessments, mastery, today)
    if not queue:
        return []

    busy = sorted(busy)
    rows: list[dict] = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        slot = free_slot(
            day,
            busy,
            block_minutes=block_minutes,
            day_start_hour=day_start_hour,
            day_end_hour=day_end_hour,
            tz_offset_minutes=tz_offset_minutes,
            not_before=now if offset == 0 else None,
        )
        if slot is None:
            continue
        pick = queue[0]
        start, end = slot
        rows.append(
            {
                "title": _title(pick),
                "description": _description(pick),
                "starts_at": start.isoformat(),
                "ends_at": end.isoformat(),
                "all_day": False,
                "type": "Revision",
                "module_id": pick["module_id"],
            }
        )
        # The slot is taken now, and the topic steps back so tomorrow goes to
        # the next weakest one; it returns once the others have had a turn.
        busy.append(slot)
        pick["score"] *= PICK_DECAY
        queue.sort(key=lambda q: (-q["score"], q["module_code"], q["teaching_week"] or 0))
    return rows


# The calendar type an assessment's milestone is drawn as.
MILESTONE_TYPES = {"quiz": "Quiz", "midterm": "Exam", "final": "Exam"}

# Ends the title of an assessment whose day is a guess: the outline gave only
# a week (or nothing, for a final), so it sits on that week's Monday.
TBC_SUFFIX = " (T.B.C)"


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def milestone_title(module_code: str, name: str, tbc: bool = False) -> str:
    """"<code> <name>", plus TBC_SUFFIX when the day is not confirmed."""
    suffix = TBC_SUFFIX if tbc else ""
    return f"{module_code} {name}".strip()[: 200 - len(suffix)] + suffix


def strip_tbc(title: str) -> str:
    return title[: -len(TBC_SUFFIX)].rstrip() if title.endswith(TBC_SUFFIX) else title


def milestone_rows(assessments: list[dict]) -> list[dict]:
    """An all-day marker for every assessment with a date. One whose date was
    only inferred (from its week, or the exam period for a final) falls on
    that Monday and is titled "... (T.B.C)" until the student gives the day.

    Each row carries its assessment_id, which is how routes/schedule.py finds
    the marker again on a second run rather than adding a twin.
    """
    rows = []
    for item in assessments:
        due = item.get("due")
        if due is None:
            continue
        start = datetime.combine(due, time.min, tzinfo=timezone.utc)
        last = item.get("due_end") or due
        days = max((last - due).days, 0) + 1
        if item.get("teaching_week"):
            when = f"week {item['teaching_week']}"
        elif item.get("inferred") or days > 1:
            when = "exam period"
        else:
            when = "date from your outline"
        weight = f", {item['weight_percent']:g}% of the grade" if item.get("weight_percent") is not None else ""
        fmt = f" {item['format']}" if item.get("format") else ""
        rows.append(
            {
                "title": milestone_title(item["module_code"], item["name"], bool(item.get("inferred"))),
                "description": f"{PLAN_TAG} {item.get('module_name') or item['module_code']}: {when}{weight}.{fmt}",
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(days=days)).isoformat(),
                "all_day": True,
                "type": MILESTONE_TYPES.get(item.get("kind") or "", "Deadline"),
                "module_id": item["module_id"],
                "assessment_id": item.get("assessment_id"),
            }
        )
    return rows
