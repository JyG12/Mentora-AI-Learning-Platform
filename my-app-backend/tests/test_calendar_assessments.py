import unittest
from unittest import mock

from flask import Flask

import auth
import google_sync
from routes import calendar
from tests.fakes import FakeSupabase

USER = "auth0|u1"
MODULE = "33333333-3333-4333-8333-333333333333"
EVENT = "11111111-1111-4111-8111-111111111111"
SGT = "tz_offset_minutes=480"


def linked_event(**overrides):
    row = {
        "event_id": EVENT,
        "user_id": USER,
        "module_id": MODULE,
        "source": "app",
        "title": "IE2001 Midterm",
        "starts_at": "2026-10-19T16:00:00+00:00",
        "ends_at": "2026-10-20T16:00:00+00:00",
        "all_day": True,
        "type": "Exam",
        "assessment_id": "a1",
        "google_event_id": None,
    }
    row.update(overrides)
    return row


class CalendarAssessments(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(calendar.bp)
        self.client = app.test_client()
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", return_value={"sub": USER, "email_verified": True}),
            mock.patch.object(google_sync, "push_create", return_value={"synced": False}),
            mock.patch.object(google_sync, "push_update", return_value={"synced": False}),
            mock.patch.object(google_sync, "push_delete", return_value={"synced": False}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.db = FakeSupabase(
            workspaces=[{"workspace_id": "w1", "user_id": USER}],
            modules=[{"module_id": MODULE, "workspace_id": "w1", "module_code": "IE2001"}],
            assessments=[{"assessment_id": "a1", "module_id": MODULE, "name": "Midterm", "kind": "midterm", "due_date": "2026-10-20"}],
            calendar_events=[linked_event()],
        )
        patcher = mock.patch.object(calendar, "get_supabase_admin", return_value=self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assessments(self):
        return self.db.rows["assessments"]

    def create(self, **body):
        payload = {"title": "Final exam", "starts_at": "2026-11-24T16:00:00Z", "all_day": True, **body}
        return self.client.post(f"/api/calendar/events?{SGT}", json=payload)

    def test_an_exam_on_a_module_becomes_an_assessment(self):
        response = self.create(type="Exam", module_id=MODULE)
        self.assertEqual(response.status_code, 201)
        made = self.assessments()[-1]
        self.assertEqual((made["name"], made["kind"], made["due_date"], made["confirmed"]), ("Final exam", "final", "2026-11-25", True))
        event = response.get_json()["event"]
        self.assertEqual((event["title"], event["assessment_id"]), ("IE2001 Final exam", made["assessment_id"]))

    def test_a_typed_module_code_is_not_doubled(self):
        self.create(type="Quiz", module_id=MODULE, title="IE2001 Quiz 2")
        self.assertEqual((self.assessments()[-1]["name"], self.assessments()[-1]["kind"]), ("Quiz 2", "quiz"))
        self.assertEqual(self.db.rows["calendar_events"][-1]["title"], "IE2001 Quiz 2")

    def test_a_timed_event_is_dated_by_the_students_day(self):
        # 7am on the 25th in Singapore is still the 24th in UTC.
        self.create(type="Exam", module_id=MODULE, all_day=False, starts_at="2026-11-24T23:00:00Z")
        self.assertEqual(self.assessments()[-1]["due_date"], "2026-11-25")

    def test_a_lecture_or_an_event_without_a_module_is_just_an_event(self):
        self.create(type="Lecture", module_id=MODULE)
        self.create(type="Exam")
        self.assertEqual(len(self.assessments()), 1)

    def test_moving_the_event_moves_the_due_date(self):
        response = self.client.patch(f"/api/calendar/events/{EVENT}?{SGT}", json={"starts_at": "2026-10-21T16:00:00Z"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.assessments()[0]["due_date"], "2026-10-22")

    def test_renaming_the_event_renames_the_assessment(self):
        response = self.client.patch(f"/api/calendar/events/{EVENT}", json={"title": "Midterm test"})
        self.assertEqual(self.assessments()[0]["name"], "Midterm test")
        self.assertEqual(response.get_json()["event"]["title"], "IE2001 Midterm test")

    def tbc(self):
        self.db.rows["calendar_events"][0]["title"] = "IE2001 Midterm (T.B.C)"
        self.db.rows["assessments"][0]["due_date"] = None

    def test_renaming_a_tbc_event_keeps_tbc_out_of_the_name(self):
        self.tbc()
        response = self.client.patch(f"/api/calendar/events/{EVENT}", json={"title": "IE2001 Midterm test (T.B.C)"})
        self.assertEqual(self.assessments()[0]["name"], "Midterm test")
        self.assertEqual(response.get_json()["event"]["title"], "IE2001 Midterm test (T.B.C)")

    def test_moving_a_tbc_event_confirms_it(self):
        self.tbc()
        response = self.client.patch(
            f"/api/calendar/events/{EVENT}?{SGT}",
            json={"title": "IE2001 Midterm (T.B.C)", "starts_at": "2026-10-21T16:00:00Z"},
        )
        self.assertEqual((self.assessments()[0]["name"], self.assessments()[0]["due_date"]), ("Midterm", "2026-10-22"))
        self.assertEqual(response.get_json()["event"]["title"], "IE2001 Midterm")

    def test_it_cannot_stop_being_an_assessment(self):
        for body in ({"type": "Lecture"}, {"module_id": None}):
            self.assertEqual(self.client.patch(f"/api/calendar/events/{EVENT}", json=body).status_code, 400)
        self.assertEqual(self.assessments()[0]["name"], "Midterm")

    def test_deleting_needs_to_mean_the_assessment_too(self):
        refused = self.client.delete(f"/api/calendar/events/{EVENT}")
        self.assertEqual((refused.status_code, refused.get_json()["assessment_id"]), (409, "a1"))
        self.assertEqual(len(self.db.rows["calendar_events"]), 1)

        done = self.client.delete(f"/api/calendar/events/{EVENT}?assessment=delete")
        self.assertEqual(done.status_code, 200)
        self.assertEqual((self.db.rows["calendar_events"], self.assessments()), ([], []))

    def test_the_offset_is_not_a_body_field(self):
        self.assertEqual(self.create(tz_offset_minutes=480).status_code, 400)


if __name__ == "__main__":
    unittest.main()
