import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fake_supabase import FakeSupabase

import public_holidays
from public_holidays import parse

ROWS = [
    {"_id": 1, "date": "2027-01-01", "day": "Friday", "holiday": "New Year’s Day"},
    {"_id": 2, "date": "2027-02-07", "day": "Sunday", "holiday": "Chinese New Year"},
    {"_id": 3, "date": "2027-02-08", "day": "Monday", "holiday": "Chinese  New Year (Observed) "},
    {"_id": 4, "date": "2027-02-08", "day": "Monday", "holiday": "Chinese New Year (Observed)"},  # duplicate
    {"_id": 5, "date": "TBC", "day": "", "holiday": "Polling Day"},  # no date yet
    {"_id": 6, "date": "2027-03-10", "day": "Wednesday", "holiday": ""},
]


def response(records, total):
    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"result": {"records": records, "total": total}})


class ParseTests(unittest.TestCase):
    def test_tidies_and_skips_bad_rows(self):
        self.assertEqual(
            parse(ROWS),
            [
                {"date": "2027-01-01", "name": "New Year's Day"},
                {"date": "2027-02-07", "name": "Chinese New Year"},
                {"date": "2027-02-08", "name": "Chinese New Year (Observed)"},
            ],
        )


class FetchTests(unittest.TestCase):
    @patch("public_holidays.requests.get")
    def test_pages_through_the_dataset(self, get):
        get.side_effect = [response(ROWS[:2], 3), response(ROWS[2:3], 3)]
        self.assertEqual(len(public_holidays.fetch()), 3)
        self.assertEqual(get.call_args_list[1].kwargs["params"]["offset"], 2)
        self.assertEqual(get.call_args.kwargs["params"]["resource_id"], public_holidays.DATASET)

    @patch("public_holidays.requests.get", return_value=response([], 0))
    def test_an_empty_answer_is_an_error_not_an_empty_list(self, _get):
        with self.assertRaises(ValueError):
            public_holidays.fetch()


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.db = {"public_holidays": []}
        p = patch("public_holidays.get_supabase_admin", return_value=FakeSupabase(self.db))
        p.start()
        self.addCleanup(p.stop)
        public_holidays._last_attempt = 0.0

    @patch("public_holidays.fetch", return_value=[{"date": "2027-01-01", "name": "New Year's Day"}])
    def test_first_read_fetches_then_waits_a_week(self, fetch):
        public_holidays.ensure_fresh()
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(public_holidays.stored(), [{"date": "2027-01-01", "name": "New Year's Day"}])
        public_holidays._last_attempt = 0.0  # a new server process
        public_holidays.ensure_fresh()
        self.assertEqual(fetch.call_count, 1)  # fetched today: still fresh

    @patch("public_holidays.fetch", return_value=[{"date": "2028-01-01", "name": "New Year's Day"}])
    def test_a_week_old_list_is_refreshed(self, fetch):
        old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
        self.db["public_holidays"].append({"holiday_date": "2027-01-01", "name": "New Year's Day", "fetched_at": old})
        public_holidays.ensure_fresh()
        self.assertEqual(fetch.call_count, 1)
        self.assertIn({"date": "2028-01-01", "name": "New Year's Day"}, public_holidays.stored())

    @patch("public_holidays.fetch", side_effect=RuntimeError("data.gov.sg is down"))
    def test_failure_keeps_the_stored_list_and_backs_off(self, fetch):
        self.db["public_holidays"].append({"holiday_date": "2027-01-01", "name": "New Year's Day",
                                           "fetched_at": "2020-01-01T00:00:00+00:00"})
        public_holidays.ensure_fresh()  # must not raise
        self.assertEqual(public_holidays.stored(), [{"date": "2027-01-01", "name": "New Year's Day"}])
        public_holidays.ensure_fresh()  # within the hour: no second attempt
        self.assertEqual(fetch.call_count, 1)

    def test_unreadable_table_reads_as_empty(self):
        with patch("public_holidays.get_supabase_admin", side_effect=RuntimeError("no table")):
            self.assertEqual(public_holidays.stored(), [])
            public_holidays.ensure_fresh()  # must not raise


class RouteTests(unittest.TestCase):
    def setUp(self):
        from app import app

        self.db = {"academic_semesters": [], "public_holidays": [
            {"holiday_date": "2026-12-25", "name": "Christmas Day", "fetched_at": datetime.now(timezone.utc).isoformat()}]}
        fake = FakeSupabase(self.db)
        for p in (
            patch("routes.academic_calendar.get_supabase_admin", return_value=fake),
            patch("public_holidays.get_supabase_admin", return_value=fake),
            patch.dict("os.environ", {"ADMIN_EMAILS": "admin@ntu.edu.sg"}),
        ):
            p.start()
            self.addCleanup(p.stop)
        public_holidays._last_attempt = 0.0
        self.client = app.test_client()
        self.headers = {"Authorization": "Bearer t"}

    def claims(self, email):
        return patch("auth._verify_id_token", return_value={"sub": "auth0|x", "email": email, "email_verified": True})

    def test_calendar_includes_public_holidays(self):
        with self.claims("student@e.ntu.edu.sg"), patch("public_holidays.fetch") as fetch:
            body = self.client.get("/api/academic-calendar", headers=self.headers).json
        fetch.assert_not_called()  # fetched just now: fresh
        self.assertEqual(body["public_holidays"], [{"date": "2026-12-25", "name": "Christmas Day"}])

    def test_sync_is_admin_only(self):
        with self.claims("student@e.ntu.edu.sg"):
            self.assertEqual(self.client.post("/api/public-holidays/sync", headers=self.headers).status_code, 403)
        with self.claims("admin@ntu.edu.sg"), patch("public_holidays.fetch", return_value=[{"date": "2027-01-01", "name": "New Year's Day"}]):
            res = self.client.post("/api/public-holidays/sync", headers=self.headers)
        self.assertEqual(res.json, {"holidays": 1})


if __name__ == "__main__":
    unittest.main()
