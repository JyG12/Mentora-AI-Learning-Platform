"""POST /api/calendar/timetable: an upload straight onto the calendar, with the
AI and Google faked."""

import io
import unittest
from unittest import mock

from flask import Flask

import auth
import gemini
import google_sync
from routes import schedule as schedule_routes
from routes import timetable
from tests.fakes import FakeSupabase

USER = "auth0|u1"

READ = [
    {"course_code": "SC2001", "class_type": "LEC", "day": "MON", "start_time": "09:30", "end_time": "11:20", "venue": "LT2A", "weeks": []},
    {"course_code": "SC2001", "class_type": "LAB", "day": "THU", "start_time": "14:30", "end_time": "16:20", "weeks": [1, 3, 5]},
    {"course_code": "MH1810", "class_type": "TUT", "day": "WED", "start_time": "10:30", "end_time": "11:20", "weeks": [2]},
    {"course_code": "??", "class_type": "LEC", "day": "", "start_time": "", "end_time": ""},
]


class TimetableImport(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(timetable.bp)
        self.client = app.test_client()
        self.db = FakeSupabase(
            # No academic calendar: week 1 comes from the workspace.
            academic_semesters=[],
            workspaces=[{"workspace_id": "w1", "user_id": USER, "start_date": "2026-08-10"}],
            modules=[{"module_id": "m1", "workspace_id": "w1", "module_code": "SC2001", "name": "Algorithms"}],
            calendar_events=[
                {"event_id": "old", "user_id": USER, "origin": "timetable", "google_event_id": "g-old"},
                {"event_id": "mine", "user_id": USER, "origin": None, "title": "Gym"},
            ],
        )
        self.extract = mock.Mock(return_value=READ)
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", return_value={"sub": USER, "email_verified": True}),
            mock.patch.object(gemini, "extract_timetable", self.extract),
            mock.patch.object(google_sync, "push_create", return_value={"synced": True, "connected": True}),
            mock.patch.object(google_sync, "push_delete", return_value={"synced": True}),
            mock.patch.object(timetable, "get_supabase_admin", return_value=self.db),
            mock.patch.object(schedule_routes, "get_supabase_admin", return_value=self.db),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def upload(self, **form):
        return self.client.post(
            "/api/calendar/timetable",
            data={"file": (io.BytesIO(b"png"), "stars.png", "image/png"), **form},
            content_type="multipart/form-data",
        )

    def test_classes_go_straight_onto_the_calendar(self):
        response = self.upload(tz="Asia/Singapore")
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        body = response.get_json()
        self.assertEqual((body["created"], body["removed"], body["google"]["synced"]), (3, 1, 3))
        self.assertEqual(len(body["skipped"]), 1)
        events = {e["event_id"]: e for e in self.db.rows["calendar_events"]}
        self.assertNotIn("old", events)  # the earlier import is replaced
        self.assertIn("mine", events)  # nothing else is touched
        made = [e for e in events.values() if e.get("origin") == "timetable"]
        lecture = next(e for e in made if e["title"] == "SC2001 Lecture")
        self.assertEqual((lecture["module_id"], lecture["location"]), ("m1", "LT2A"))
        self.assertEqual(lecture["recurrence"]["exceptions"], ["2026-09-28"])  # recess
        tutorial = next(e for e in made if e["title"] == "MH1810 Tutorial")
        self.assertIsNone(tutorial["module_id"])  # no classroom, and none was asked for

    def test_add_modules_makes_the_missing_classroom(self):
        with mock.patch("ingest.resolve_module", return_value={"module_id": "m2"}) as resolve:
            response = self.upload(add_modules="true")
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["modules_added"], ["MH1810"])
        resolve.assert_called_once_with(USER, None, "MH1810")

    def test_no_week_dates_means_no_ai_call(self):
        self.db.rows["workspaces"][0]["start_date"] = None
        response = self.upload()
        self.assertEqual(response.status_code, 422)
        self.extract.assert_not_called()

    def test_nothing_readable(self):
        self.extract.return_value = [READ[-1]]
        self.assertEqual(self.upload().status_code, 422)


if __name__ == "__main__":
    unittest.main()
