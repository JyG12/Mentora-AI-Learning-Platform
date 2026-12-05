import io
import unittest
from unittest.mock import patch

from fake_supabase import FakeSupabase
from test_academic_calendar import SEM1_PERIODS

from app import app

USER = {"sub": "auth0|student", "email": "student@e.ntu.edu.sg", "email_verified": True}
ADMIN = {"sub": "auth0|admin", "email": "admin@ntu.edu.sg", "email_verified": True}
CALENDAR = {"institution": "NTU", "academic_year": "2026/2027",
            "semesters": [{"name": "Semester 1", "periods": SEM1_PERIODS}],
            "holidays": [{"name": "Deepavali", "date": "2026-11-08"}]}


class AcademicCalendarRouteTests(unittest.TestCase):
    def setUp(self):
        self.claims = ADMIN
        for p in (
            patch("auth._verify_id_token", side_effect=lambda _t: self.claims),
            patch.dict("os.environ", {"ADMIN_EMAILS": "Admin@ntu.edu.sg"}),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.db = {}
        fake = patch("routes.academic_calendar.get_supabase_admin", return_value=FakeSupabase(self.db))
        fake.start()
        self.addCleanup(fake.stop)
        self.client = app.test_client()
        self.headers = {"Authorization": "Bearer t"}

    def save(self, body=CALENDAR):
        return self.client.post("/api/academic-calendar", json=body, headers=self.headers)

    def test_typed_periods_save_and_read_back_as_weeks(self):
        res = self.save()
        self.assertEqual(res.status_code, 200, res.json)
        self.assertTrue(res.json["saved"])
        self.assertEqual(res.json["semesters"][0]["short"], "AY26/27 S1")

        self.claims = USER  # any signed-in student can read it
        body = self.client.get("/api/academic-calendar", headers=self.headers).json
        sem = body["semesters"][0]
        self.assertEqual((sem["short"], sem["start_date"], sem["end_date"]), ("AY26/27 S1", "2026-08-10", "2026-12-05"))
        week8 = next(w for w in sem["weeks"] if w["label"] == "Week 8")
        # The example that started this: 5-11 Oct 2026 is Week 8 of AY26/27 S1.
        self.assertEqual((week8["start_date"], week8["end_date"]), ("2026-10-05", "2026-10-11"))
        self.assertEqual([w["label"] for w in sem["weeks"]][7], "Recess Week")
        self.assertEqual(sem["holidays"], [{"name": "Deepavali", "date": "2026-11-08"}])
        self.assertIn("today", body)

    def test_resaving_replaces_weeks_and_keeps_the_semester(self):
        self.save()
        sid = self.db["academic_semesters"][0]["semester_id"]
        self.save()
        self.assertEqual([s["semester_id"] for s in self.db["academic_semesters"]], [sid])
        self.assertEqual(len(self.db["academic_weeks"]), 17)
        self.assertEqual(len(self.db["academic_holidays"]), 1)

    def test_dry_run_saves_nothing(self):
        res = self.save(dict(CALENDAR, dry_run=True))
        self.assertFalse(res.json["saved"])
        self.assertEqual(res.json["warnings"], [])
        self.assertNotIn("academic_semesters", self.db)

    def test_bad_input(self):
        self.assertEqual(self.save({"academic_year": "2026/2027"}).status_code, 400)
        self.assertEqual(self.save({"academic_year": "2026/2027", "semesters": [{"name": "S1", "periods": []}]}).status_code, 422)
        self.assertEqual(self.save(dict(CALENDAR, academic_year="")).status_code, 422)

    def test_only_admins_save(self):
        self.claims = USER
        self.assertEqual(self.save().status_code, 403)
        self.assertNotIn("academic_semesters", self.db)

    @patch("gemini.extract_academic_calendar", return_value=CALENDAR)
    def test_file_upload_goes_through_gemini(self, extract):
        res = self.client.post("/api/academic-calendar", headers=self.headers, content_type="multipart/form-data",
                               data={"file": (io.BytesIO(b"%PDF"), "AY2026-27 calendar.pdf"), "dry_run": "true"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(extract.call_args.args[1], "application/pdf")
        self.assertEqual(res.json["semesters"][0]["weeks"][8]["label"], "Week 8")


if __name__ == "__main__":
    unittest.main()
