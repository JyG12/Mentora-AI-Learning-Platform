"""The revision planner's pure logic: scoring, slot picking and spreading.

No database, no Gemini. The route around it is covered by the end-to-end run.
"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

import schedule

NOW = datetime(2026, 10, 2, 8, 0, tzinfo=timezone.utc)  # 16:00 in Singapore
SGT = 8 * 60


def assessment(module="IE2001", name="Midterm", due=None, weight=30.0, kind="midterm", week=None):
    return {
        "module_id": module,
        "module_code": module,
        "module_name": module,
        "name": name,
        "kind": kind,
        "teaching_week": week,
        "due": due,
        "weight_percent": weight,
    }


def mastery(module="IE2001", week=4, score=0.9, topic=None):
    return {
        "module_id": module,
        "module_code": module,
        "module_name": module,
        "teaching_week": week,
        "topic": topic,
        "mastery": score,
    }


class WeekDates(unittest.TestCase):
    def test_week_one_is_the_first_friday(self):
        self.assertEqual(schedule.week_due_date(date(2026, 8, 10), 1), date(2026, 8, 14))

    def test_recess_week_shifts_the_second_half(self):
        # Week 7 is 6 weeks on; week 8 is 8 weeks on, the recess sits between.
        self.assertEqual(schedule.week_due_date(date(2026, 8, 10), 7), date(2026, 9, 25))
        self.assertEqual(schedule.week_due_date(date(2026, 8, 10), 8), date(2026, 10, 9))

    def test_no_start_no_date(self):
        self.assertIsNone(schedule.week_due_date(None, 3))
        self.assertIsNone(schedule.week_due_date(date(2026, 8, 10), 14))


class Queue(unittest.TestCase):
    def test_weakest_topic_first(self):
        queue = schedule.build_queue([], [mastery(week=2, score=0.3), mastery(week=7, score=0.9)], NOW.date())
        self.assertEqual([q["teaching_week"] for q in queue], [2, 7])

    def test_an_imminent_assessment_outranks_a_weak_topic_elsewhere(self):
        soon = assessment(module="QE210", due=NOW.date() + timedelta(days=2), weight=40)
        queue = schedule.build_queue(
            [soon], [mastery(module="IE2001", week=2, score=0.3), mastery(module="QE210", week=5, score=0.7)], NOW.date()
        )
        self.assertEqual(queue[0]["module_code"], "QE210")
        self.assertEqual(queue[0]["assessment"], "Midterm")

    def test_a_module_with_no_mastery_but_an_exam_still_gets_a_block(self):
        queue = schedule.build_queue([assessment(due=NOW.date() + timedelta(days=5))], [], NOW.date())
        self.assertEqual(len(queue), 1)
        self.assertIsNone(queue[0]["mastery"])
        self.assertIn("Midterm", queue[0]["topic"])

    def test_assessments_past_or_far_off_do_not_pull(self):
        gone = assessment(due=NOW.date() - timedelta(days=1))
        far = assessment(due=NOW.date() + timedelta(days=60))
        self.assertEqual(schedule.build_queue([gone, far], [], NOW.date()), [])


class Slots(unittest.TestCase):
    def test_first_free_block_in_local_hours(self):
        day = date(2026, 10, 3)
        slot = schedule.free_slot(day, [], block_minutes=60, day_start_hour=9, day_end_hour=21, tz_offset_minutes=SGT)
        # 09:00 SGT is 01:00 UTC.
        self.assertEqual(slot[0], datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc))

    def test_skips_over_a_lecture(self):
        day = date(2026, 10, 3)
        lecture = (datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc), datetime(2026, 10, 3, 3, 0, tzinfo=timezone.utc))
        slot = schedule.free_slot(day, [lecture], block_minutes=60, day_start_hour=9, day_end_hour=21, tz_offset_minutes=SGT)
        self.assertEqual(slot[0], lecture[1])

    def test_today_never_lands_in_the_past(self):
        slot = schedule.free_slot(
            NOW.date() + timedelta(days=0), [], block_minutes=60, day_start_hour=9, day_end_hour=21,
            tz_offset_minutes=SGT, not_before=NOW,
        )
        self.assertGreaterEqual(slot[0], NOW)

    def test_a_full_day_yields_nothing(self):
        day = date(2026, 10, 3)
        allday = (datetime(2026, 10, 2, 16, 0, tzinfo=timezone.utc), datetime(2026, 10, 3, 16, 0, tzinfo=timezone.utc))
        self.assertIsNone(
            schedule.free_slot(day, [allday], block_minutes=60, day_start_hour=9, day_end_hour=21, tz_offset_minutes=SGT)
        )


class Plan(unittest.TestCase):
    def test_one_block_a_day_spread_across_topics(self):
        rows = schedule.plan_revision(
            assessments=[],
            mastery=[mastery(week=2, score=0.3, topic="Formulating LPs"), mastery(week=5, score=0.4, topic="Simplex")],
            busy=[],
            now=NOW,
            days=4,
            tz_offset_minutes=SGT,
        )
        self.assertEqual(len(rows), 4)
        topics = [r["title"] for r in rows]
        # The weakest first, then the other, rather than the same one four times.
        self.assertEqual(topics[0], "IE2001 Week 2")
        self.assertEqual(topics[1], "IE2001 Week 5")
        self.assertIn("Revise Formulating LPs.", rows[0]["description"])
        self.assertTrue(all(r["type"] == "Revision" and schedule.PLAN_TAG in r["description"] for r in rows))
        days = {r["starts_at"][:10] for r in rows}
        self.assertEqual(len(days), 4)

    def test_title_without_a_week(self):
        due = (NOW + timedelta(days=3)).date()
        rows = schedule.plan_revision(
            assessments=[{"module_id": "EE3101", "module_code": "EE3101", "module_name": "EM", "name": "Quiz 2", "kind": "quiz", "due": due, "weight_percent": 10}],
            mastery=[],
            busy=[],
            now=NOW,
            days=1,
            tz_offset_minutes=SGT,
        )
        self.assertEqual(rows[0]["title"], "EE3101 Quiz 2")

    def test_nothing_to_revise_means_no_blocks(self):
        self.assertEqual(schedule.plan_revision(assessments=[], mastery=[], busy=[], now=NOW), [])

    def test_blocks_do_not_collide_with_each_other_or_the_calendar(self):
        busy = [(datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc), datetime(2026, 10, 3, 2, 0, tzinfo=timezone.utc))]
        rows = schedule.plan_revision(
            assessments=[], mastery=[mastery(score=0.2)], busy=busy, now=NOW, days=3, tz_offset_minutes=SGT
        )
        intervals = [(datetime.fromisoformat(r["starts_at"]), datetime.fromisoformat(r["ends_at"])) for r in rows] + busy
        for i, (s1, e1) in enumerate(intervals):
            for s2, e2 in intervals[i + 1 :]:
                self.assertFalse(s1 < e2 and s2 < e1, f"{s1}-{e1} overlaps {s2}-{e2}")


class Milestones(unittest.TestCase):
    def test_dated_assessments_become_all_day_markers(self):
        rows = schedule.milestone_rows(
            [assessment(due=date(2026, 10, 20)), assessment(name="Project", kind="project", due=None)]
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "IE2001 Midterm")
        self.assertEqual(rows[0]["type"], "Exam")
        self.assertTrue(rows[0]["all_day"])
        self.assertEqual(rows[0]["starts_at"][:10], "2026-10-20")

    def test_other_kinds_are_deadlines(self):
        rows = schedule.milestone_rows([assessment(name="Report", kind="assignment", due=date(2026, 11, 1))])
        self.assertEqual(rows[0]["type"], "Deadline")


if __name__ == "__main__":
    unittest.main()
