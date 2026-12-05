"""Repeating events through /api/calendar/events: listed per occurrence, moved
as a series, and deleted one occurrence at a time."""

import unittest
from unittest import mock

from flask import Flask

import auth
import google_sync
from routes import calendar
from routes import schedule as schedule_routes
from tests.fakes import FakeSupabase

USER = "auth0|u1"
MODULE = "33333333-3333-4333-8333-333333333333"
EVENT = "11111111-1111-4111-8111-111111111111"

# Mondays 9:30-11:20 in Singapore from 10 Aug, through 9 Nov, skipping recess.
WEEKLY = {"freq": "weekly", "interval": 1, "until": "2026-11-09", "tz": "Asia/Singapore", "exceptions": ["2026-09-28"]}


def lecture(**overrides):
    row = {
        "event_id": EVENT,
        "user_id": USER,
        "module_id": None,
        "source": "app",
        "title": "SC2001 Lecture",
        "starts_at": "2026-08-10T01:30:00+00:00",
        "ends_at": "2026-08-10T03:20:00+00:00",
        "all_day": False,
        "type": "Lecture",
        "assessment_id": None,
        "google_event_id": None,
        "recurrence": WEEKLY,
    }
    row.update(overrides)
    return row


class RepeatingEvents(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(calendar.bp)
        self.client = app.test_client()
        self.db = FakeSupabase(
            workspaces=[{"workspace_id": "w1", "user_id": USER}],
            modules=[{"module_id": MODULE, "workspace_id": "w1", "module_code": "SC2001"}],
            calendar_events=[lecture()],
        )
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", return_value={"sub": USER, "email_verified": True}),
            mock.patch.object(google_sync, "sync_range", return_value={"connected": False}),
            mock.patch.object(google_sync, "push_create", return_value={"synced": False}),
            mock.patch.object(google_sync, "push_update", return_value={"synced": False}),
            mock.patch.object(google_sync, "push_delete", return_value={"synced": False}),
            mock.patch.object(calendar, "get_supabase_admin", return_value=self.db),
            mock.patch.object(schedule_routes, "get_supabase_admin", return_value=self.db),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def stored(self):
        return self.db.rows["calendar_events"][0]

    def listed(self, start="2026-09-14T00:00:00Z", end="2026-10-12T00:00:00Z"):
        response = self.client.get(f"/api/calendar/events?start={start}&end={end}")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()["events"]

    def test_the_range_gets_each_occurrence_in_it(self):
        events = self.listed()
        # 14, 21 Sep, (28 Sep is recess), 5 Oct.
        self.assertEqual(
            [e["starts_at"] for e in events],
            ["2026-09-14T01:30:00+00:00", "2026-09-21T01:30:00+00:00", "2026-10-05T01:30:00+00:00"],
        )
        self.assertEqual({e["event_id"] for e in events}, {EVENT})
        self.assertEqual(events[0]["occurrence_start"], events[0]["starts_at"])

    def test_moving_one_occurrence_moves_the_series(self):
        # Drag 5 Oct's lecture to Tuesday 6 Oct, an hour later.
        response = self.client.patch(
            f"/api/calendar/events/{EVENT}?occurrence=2026-10-05T01:30:00%2B00:00",
            json={"starts_at": "2026-10-06T02:30:00Z", "ends_at": "2026-10-06T04:20:00Z"},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        row = self.stored()
        self.assertEqual((row["starts_at"], row["ends_at"]), ("2026-08-11T02:30:00+00:00", "2026-08-11T04:20:00+00:00"))
        # Recess moved with it, so the Tuesday lecture still skips that week.
        self.assertEqual(row["recurrence"]["exceptions"], ["2026-09-29"])

    def test_deleting_one_occurrence_skips_that_day(self):
        response = self.client.delete(f"/api/calendar/events/{EVENT}?occurrence=2026-09-21T01:30:00%2B00:00")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(self.stored()["recurrence"]["exceptions"], ["2026-09-21", "2026-09-28"])
        self.assertEqual([e["starts_at"][:10] for e in self.listed()], ["2026-09-14", "2026-10-05"])

    def test_deleting_without_an_occurrence_removes_the_series(self):
        response = self.client.delete(f"/api/calendar/events/{EVENT}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.db.rows["calendar_events"], [])

    def test_create_and_stop_repeating(self):
        response = self.client.post(
            "/api/calendar/events",
            json={"title": "Gym", "starts_at": "2026-10-01T10:00:00Z", "recurrence": {"freq": "daily", "tz": "Asia/Singapore"}},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        made = response.get_json()["event"]
        self.assertEqual(made["recurrence"]["freq"], "daily")
        response = self.client.patch(f"/api/calendar/events/{EVENT}", json={"recurrence": None})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["event"]["recurrence"])

    def test_an_assessment_cannot_repeat(self):
        response = self.client.post(
            "/api/calendar/events",
            json={
                "title": "Quiz",
                "type": "Quiz",
                "module_id": MODULE,
                "starts_at": "2026-10-01T10:00:00Z",
                "recurrence": {"freq": "weekly"},
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("cannot repeat", response.get_json()["error"])

    def test_the_repeat_cannot_end_before_it_starts(self):
        response = self.client.patch(f"/api/calendar/events/{EVENT}", json={"recurrence": {**WEEKLY, "until": "2026-08-01"}})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
