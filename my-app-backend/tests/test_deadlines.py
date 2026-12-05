"""GET /api/deadlines: which calendar events reach the Tests & Deadlines page.

A fake Supabase stands in for the tables; no database, no Google.
"""

from __future__ import annotations

import unittest
from datetime import datetime, time, timedelta, timezone
from unittest import mock

from flask import Flask

import auth
from routes import schedule as routes

USER_ID = "auth0|u1"
SGT = 8 * 60
TODAY = datetime.now(timezone.utc).date()


class FakeQuery:
    """Just enough of the Supabase query builder for the deadlines read."""

    def __init__(self, rows):
        self.rows, self.filters, self.negate = rows, [], False

    def select(self, *_):
        return self

    @property
    def not_(self):
        self.negate = True
        return self

    def is_(self, column, value):
        assert value == "null"
        negate, self.negate = self.negate, False
        self.filters.append(lambda row: (row.get(column) is None) != negate)
        return self

    def eq(self, column, value):
        self.filters.append(lambda row: row.get(column) == value)
        return self

    def in_(self, column, values):
        self.filters.append(lambda row: row.get(column) in values)
        return self

    def lt(self, column, value):
        self.filters.append(lambda row: row.get(column, "") < value)
        return self

    def gt(self, column, value):
        self.filters.append(lambda row: row.get(column, "") > value)
        return self

    def order(self, column):
        self.order_by = column
        return self

    def limit(self, _):
        return self

    def execute(self):
        matched = [row for row in self.rows if all(f(row) for f in self.filters)]
        if hasattr(self, "order_by"):
            matched.sort(key=lambda row: row[self.order_by])
        return mock.Mock(data=matched)


class FakeSupabase:
    def __init__(self, **tables):
        self.tables = tables

    def table(self, name):
        return FakeQuery(self.tables.get(name, []))


def event(title, event_type, days_ahead=3, hour=2, user_id=USER_ID, **overrides):
    """An hour-long event `days_ahead` days from today, at `hour` UTC."""
    start = datetime.combine(TODAY + timedelta(days=days_ahead), time(hour), tzinfo=timezone.utc)
    row = {
        "event_id": f"event-{title}",
        "user_id": user_id,
        "module_id": None,
        "title": title,
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
        "all_day": False,
        "type": event_type,
        "source": "app",
    }
    row.update(overrides)
    return row


class DeadlinesTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(routes.bp)
        self.client = app.test_client()
        claims = {"sub": USER_ID, "email_verified": True}
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", return_value=claims),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def get(self, query="", **tables):
        with mock.patch.object(routes, "get_supabase_admin", return_value=FakeSupabase(**tables)):
            response = self.client.get(f"/api/deadlines{query}")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()["deadlines"]

    def test_only_quizzes_exams_and_deadlines_are_listed(self):
        rows = self.get(
            calendar_events=[
                event("Lecture 5", "Lecture"),
                event("Tutorial 5", "Tutorial"),
                event("Revise week 4", "Revision"),
                event("Quiz 2", "Quiz", days_ahead=1),
                event("Lab report", "Deadline", days_ahead=2),
                event("Final", "Exam", days_ahead=30),
            ]
        )
        self.assertEqual([r["name"] for r in rows], ["Quiz 2", "Lab report", "Final"])

    def test_the_saved_type_is_kept_beside_the_page_label(self):
        rows = self.get(
            calendar_events=[
                event("Quiz 2", "Quiz", days_ahead=1),
                event("Lab report", "Deadline", days_ahead=2),
                event("Final", "Exam", days_ahead=3),
            ]
        )
        self.assertEqual([r["event_type"] for r in rows], ["Quiz", "Deadline", "Exam"])
        self.assertEqual([r["type"] for r in rows], ["Exam", "Assignment", "Exam"])

    def test_a_calendar_row_carries_its_times(self):
        saved = event("Quiz 2", "Quiz")
        (row,) = self.get(calendar_events=[saved])
        self.assertEqual(row["starts_at"], saved["starts_at"])
        self.assertEqual(row["ends_at"], saved["ends_at"])
        self.assertFalse(row["all_day"])

    def test_another_users_events_are_left_out(self):
        rows = self.get(calendar_events=[event("Their exam", "Exam", user_id="auth0|u2")])
        self.assertEqual(rows, [])

    def test_past_and_far_off_events_are_left_out(self):
        rows = self.get(
            calendar_events=[
                event("Last month", "Exam", days_ahead=-30),
                event("Next year", "Exam", days_ahead=routes.DEADLINE_HORIZON_DAYS + 5),
            ]
        )
        self.assertEqual(rows, [])

    def test_the_date_is_the_students_day(self):
        # All day in Singapore: local midnight is 16:00 UTC the day before.
        saved = event("Lab report", "Deadline", days_ahead=2, hour=16, all_day=True)
        (utc_row,) = self.get(calendar_events=[saved])
        (local_row,) = self.get(f"?tz_offset_minutes={SGT}", calendar_events=[saved])
        self.assertEqual(utc_row["date"], (TODAY + timedelta(days=2)).isoformat())
        self.assertEqual(local_row["date"], (TODAY + timedelta(days=3)).isoformat())

    def test_an_assessment_and_its_marker_appear_once(self):
        due = TODAY + timedelta(days=5)
        marker = event("IE2001 Midterm", "Exam", days_ahead=5, hour=0, all_day=True, module_id="m1")
        for query in ("", f"?tz_offset_minutes={SGT}", "?tz_offset_minutes=-300"):
            rows = self.get(
                query,
                workspaces=[{"workspace_id": "w1", "user_id": USER_ID, "start_date": None}],
                modules=[{"module_id": "m1", "workspace_id": "w1", "module_code": "IE2001", "name": "Stats"}],
                assessments=[
                    {
                        "assessment_id": "a1",
                        "module_id": "m1",
                        "name": "Midterm",
                        "kind": "midterm",
                        "due_date": due.isoformat(),
                        "weight_percent": 30,
                    }
                ],
                calendar_events=[marker],
            )
            self.assertEqual([(r["id"], r["source"], r["event_type"]) for r in rows], [("a1", "plan", "Exam")])


if __name__ == "__main__":
    unittest.main()
