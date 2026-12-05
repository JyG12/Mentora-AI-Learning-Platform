import unittest
from datetime import date
from unittest import mock

from flask import Flask

from routes import schedule as schedule_routes
from tests.fakes import FakeSupabase

USER = "auth0|u1"


def semester(sid, start, end, week_one):
    return {
        "semester_id": sid,
        "start_date": start,
        "end_date": end,
        "weeks": [
            {"week_type": "orientation", "teaching_week": None, "start_date": date.fromisoformat(start)},
            {"week_type": "teaching", "teaching_week": 1, "start_date": date.fromisoformat(week_one)},
        ],
    }


SEM_1 = semester("s1", "2026-08-03", "2026-12-04", "2026-08-10")
SEM_2 = semester("s2", "2027-01-11", "2027-05-07", "2027-01-11")


class CalendarWeekOne(unittest.TestCase):
    def test_the_semester_in_session(self):
        self.assertEqual(schedule_routes.calendar_week_one([SEM_1, SEM_2], date(2026, 10, 15)), date(2026, 8, 10))

    def test_between_semesters_the_next_one(self):
        self.assertEqual(schedule_routes.calendar_week_one([SEM_1, SEM_2], date(2026, 12, 20)), date(2027, 1, 11))

    def test_nothing_without_a_calendar(self):
        self.assertIsNone(schedule_routes.calendar_week_one([], date(2026, 10, 15)))


class ModulesWeekOne(unittest.TestCase):
    def setUp(self):
        context = Flask(__name__).app_context()
        context.push()
        self.addCleanup(context.pop)
        self.db = FakeSupabase(
            workspaces=[{"workspace_id": "w1", "user_id": USER, "start_date": "2026-08-17"}],
            modules=[{"module_id": "m1", "workspace_id": "w1", "module_code": "IE2001", "name": "Operations"}],
        )

    def load(self, semesters):
        with (
            mock.patch.object(schedule_routes, "get_supabase_admin", return_value=self.db),
            mock.patch.object(schedule_routes, "_academic_semesters", return_value=semesters),
        ):
            return schedule_routes._modules(USER)

    def test_the_academic_calendar_sets_week_one(self):
        _, workspaces = self.load([SEM_1, SEM_2])
        self.assertEqual(workspaces["w1"]["start_date"], "2026-08-10")

    def test_a_saved_date_stands_until_there_is_a_calendar(self):
        _, workspaces = self.load([])
        self.assertEqual(workspaces["w1"]["start_date"], "2026-08-17")


if __name__ == "__main__":
    unittest.main()
