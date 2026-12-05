import unittest
from datetime import date, timedelta
from unittest import mock

from flask import Flask

import google_sync
import schedule
from routes import schedule as schedule_routes
from tests.fakes import FakeSupabase

USER = "auth0|u1"
SGT = 8 * 60


def assessment(**overrides):
    row = {"assessment_id": "a1", "module_id": "m1", "name": "Midterm", "kind": "midterm", "due_date": "2026-10-20"}
    row.update(overrides)
    return row


def event(**overrides):
    row = {
        "event_id": "e1",
        "user_id": USER,
        "module_id": "m1",
        "source": "app",
        "title": "IE2001 Midterm",
        "description": f"{schedule.PLAN_TAG} Operations: date from your outline.",
        "starts_at": "2026-10-20T00:00:00+00:00",
        "ends_at": "2026-10-21T00:00:00+00:00",
        "all_day": True,
        "type": "Exam",
        "assessment_id": "a1",
    }
    row.update(overrides)
    return row


class SyncMilestones(unittest.TestCase):
    def setUp(self):
        self.pushes = {}
        for name in ("push_create", "push_update", "push_delete"):
            patcher = mock.patch.object(google_sync, name)
            self.pushes[name] = patcher.start()
            self.addCleanup(patcher.stop)
        context = Flask(__name__).app_context()
        context.push()
        self.addCleanup(context.pop)

    def sync(self, assessments, events, tz_offset=SGT):
        self.db = FakeSupabase(
            workspaces=[{"workspace_id": "w1", "user_id": USER, "start_date": None}],
            modules=[{"module_id": "m1", "workspace_id": "w1", "module_code": "IE2001", "name": "Operations"}],
            assessments=assessments,
            calendar_events=events,
        )
        with mock.patch.object(schedule_routes, "get_supabase_admin", return_value=self.db):
            return schedule_routes.sync_milestones(USER, ["m1"], tz_offset)

    @property
    def events(self):
        return self.db.rows["calendar_events"]

    def test_a_dated_assessment_gets_one_linked_event(self):
        self.assertEqual(self.sync([assessment()], []), {"added": 1, "moved": 0, "removed": 0})
        self.assertEqual([(e["title"], e["assessment_id"], e["type"]) for e in self.events], [("IE2001 Midterm", "a1", "Exam")])
        self.pushes["push_create"].assert_called_once()

    def test_running_again_changes_nothing(self):
        self.assertEqual(self.sync([assessment()], [event()]), {"added": 0, "moved": 0, "removed": 0})
        self.assertEqual(self.db.writes("calendar_events", "update"), [])

    def test_an_old_marker_is_linked_by_its_title_not_duplicated(self):
        result = self.sync([assessment()], [event(assessment_id=None)])
        self.assertEqual(result, {"added": 0, "moved": 0, "removed": 0})
        self.assertEqual([e["assessment_id"] for e in self.events], ["a1"])
        self.pushes["push_update"].assert_not_called()  # nothing Google shows has changed

    def test_an_all_day_event_saved_at_local_midnight_is_not_moved(self):
        # 20 October in Singapore is 16:00 UTC on the 19th.
        local = event(starts_at="2026-10-19T16:00:00+00:00", ends_at="2026-10-20T16:00:00+00:00")
        self.assertEqual(self.sync([assessment()], [local])["moved"], 0)

    def test_a_new_date_moves_the_same_event(self):
        result = self.sync([assessment(due_date="2026-10-27")], [event()])
        self.assertEqual(result, {"added": 0, "moved": 1, "removed": 0})
        self.assertEqual([(e["event_id"], e["starts_at"][:10]) for e in self.events], [("e1", "2026-10-27")])
        self.pushes["push_update"].assert_called_once()

    def test_an_exam_given_a_time_keeps_it_and_the_students_notes(self):
        timed = event(
            all_day=False,
            starts_at="2026-10-20T01:00:00+00:00",  # 9am in Singapore
            ends_at="2026-10-20T03:00:00+00:00",
            description="Bring a calculator",
        )
        self.assertEqual(self.sync([assessment()], [dict(timed)])["moved"], 0)
        self.assertEqual(self.sync([assessment(due_date="2026-10-27")], [dict(timed)])["moved"], 1)
        moved = self.events[0]
        self.assertEqual((moved["starts_at"], moved["ends_at"]), ("2026-10-27T01:00:00+00:00", "2026-10-27T03:00:00+00:00"))
        self.assertEqual(moved["description"], "Bring a calculator")

    def test_a_timed_event_is_left_alone_when_the_zone_is_unknown(self):
        # 8pm on the 20th in Singapore is still the 20th there, whatever UTC says.
        late = event(all_day=False, starts_at="2026-10-20T12:00:00+00:00", ends_at="2026-10-20T14:00:00+00:00")
        early = event(all_day=False, starts_at="2026-10-19T23:00:00+00:00", ends_at="2026-10-20T01:00:00+00:00")
        for timed in (late, early):
            self.assertEqual(self.sync([assessment()], [timed], tz_offset=None)["moved"], 0)

    def test_a_renamed_assessment_renames_its_event_in_place(self):
        result = self.sync([assessment(name="Midterm 1")], [event()])
        self.assertEqual(result, {"added": 0, "moved": 0, "removed": 0})
        self.assertEqual([(e["event_id"], e["title"]) for e in self.events], [("e1", "IE2001 Midterm 1")])

    def test_an_assessment_that_lost_its_date_loses_its_event(self):
        self.assertEqual(self.sync([assessment(due_date=None)], [event()])["removed"], 1)
        self.assertEqual(self.events, [])
        self.pushes["push_delete"].assert_called_once()

    def test_a_marker_for_nothing_goes_but_the_students_events_stay(self):
        orphan = event(event_id="e2", assessment_id=None, title="IE2001 Old quiz")
        own = event(event_id="e3", assessment_id=None, title="Study group", description="", type="Lecture")
        self.assertEqual(self.sync([assessment()], [event(), orphan, own])["removed"], 1)
        self.assertEqual(sorted(e["event_id"] for e in self.events), ["e1", "e3"])

    def test_events_go_with_assessments_about_to_be_deleted(self):
        self.db = FakeSupabase(calendar_events=[event(google_event_id="g1"), event(event_id="e2", assessment_id="a2")])
        with mock.patch.object(schedule_routes, "get_supabase_admin", return_value=self.db):
            schedule_routes.remove_assessment_events(USER, ["a1"])
        self.assertEqual([e["event_id"] for e in self.events], ["e2"])
        self.pushes["push_delete"].assert_called_once_with(USER, "g1")


def term(semester_id="s1"):
    """AY26/27 S1 as an admin would enter it: Week 1 from 10 Aug 2026, recess
    after week 6, two exam weeks after week 13."""
    weeks, monday, position = [], date(2026, 8, 10), 1
    for number in range(1, 14):
        weeks.append({"semester_id": semester_id, "position": position, "week_type": "teaching", "teaching_week": number,
                      "start_date": monday.isoformat(), "end_date": (monday + timedelta(days=6)).isoformat()})
        position += 1
        monday += timedelta(weeks=2 if number == 6 else 1)
    for _ in range(2):
        weeks.append({"semester_id": semester_id, "position": position, "week_type": "exam", "teaching_week": None,
                      "start_date": monday.isoformat(), "end_date": (monday + timedelta(days=6)).isoformat()})
        position += 1
        monday += timedelta(weeks=1)
    semester = {"semester_id": semester_id, "start_date": "2026-08-03", "end_date": monday.isoformat()}
    return [semester], weeks


class AcademicCalendarDates(SyncMilestones):
    """An assessment with a week and no date, once the academic calendar is in."""

    def sync(self, assessments, events, tz_offset=SGT, calendar=True, start_date=None):
        semesters, weeks = term() if calendar else ([], [])
        self.db = FakeSupabase(
            workspaces=[{"workspace_id": "w1", "user_id": USER, "start_date": start_date}],
            modules=[{"module_id": "m1", "workspace_id": "w1", "module_code": "IE2001", "name": "Operations"}],
            assessments=assessments,
            calendar_events=events,
            academic_semesters=semesters,
            academic_weeks=weeks,
        )
        with mock.patch.object(schedule_routes, "get_supabase_admin", return_value=self.db):
            return schedule_routes.sync_milestones(USER, ["m1"], tz_offset)

    def span(self):
        (marker,) = self.events
        return marker["starts_at"][:10], marker["ends_at"][:10]

    def test_a_week_becomes_a_tbc_marker_on_its_monday(self):
        self.sync([assessment(due_date=None, teaching_week=7, kind="quiz", name="Quiz 2")], [])
        # Week 7 is after recess: Monday 28 Sep.
        self.assertEqual(self.span(), ("2026-09-28", "2026-09-29"))
        self.assertEqual(self.events[0]["title"], "IE2001 Quiz 2 (T.B.C)")
        self.assertIn("week 7", self.events[0]["description"])

    def test_an_undated_final_falls_on_the_first_monday_of_the_exam_period(self):
        self.sync([assessment(due_date=None, teaching_week=None, kind="final", name="Final")], [])
        self.assertEqual(self.span(), ("2026-11-16", "2026-11-17"))
        self.assertEqual(self.events[0]["title"], "IE2001 Final (T.B.C)")
        self.assertIn("exam period", self.events[0]["description"])

    def test_an_exact_date_is_one_day_without_tbc(self):
        self.sync([assessment(teaching_week=7)], [])
        self.assertEqual(self.span(), ("2026-10-20", "2026-10-21"))
        self.assertEqual(self.events[0]["title"], "IE2001 Midterm")

    def test_nothing_to_go_on_gets_no_marker(self):
        self.assertEqual(self.sync([assessment(due_date=None, teaching_week=None)], [])["added"], 0)

    def test_without_an_academic_calendar_it_falls_on_the_monday(self):
        self.sync([assessment(due_date=None, teaching_week=2)], [], calendar=False, start_date="2026-08-10")
        self.assertEqual(self.span(), ("2026-08-17", "2026-08-18"))
        self.assertEqual(self.events[0]["title"], "IE2001 Midterm (T.B.C)")

    def test_an_old_week_long_marker_shrinks_to_its_monday(self):
        week = event(starts_at="2026-09-28T00:00:00+00:00", ends_at="2026-10-05T00:00:00+00:00",
                     description=f"{schedule.PLAN_TAG} Operations: week 7.")
        counts = self.sync([assessment(due_date=None, teaching_week=7)], [week])
        self.assertEqual(counts["moved"], 1)
        self.assertEqual(self.span(), ("2026-09-28", "2026-09-29"))
        self.assertEqual(self.events[0]["title"], "IE2001 Midterm (T.B.C)")
        self.assertEqual(self.sync([assessment(due_date=None, teaching_week=7)], [self.events[0]])["moved"], 0)

    def test_giving_the_date_takes_tbc_off(self):
        guess = event(title="IE2001 Midterm (T.B.C)", starts_at="2026-10-12T00:00:00+00:00",
                      ends_at="2026-10-13T00:00:00+00:00")
        self.sync([assessment(due_date="2026-10-15", teaching_week=7)], [guess])
        self.assertEqual(self.events[0]["title"], "IE2001 Midterm")
        self.assertEqual(self.span(), ("2026-10-15", "2026-10-16"))

if __name__ == "__main__":
    unittest.main()
