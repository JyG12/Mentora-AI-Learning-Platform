"""The dashboard's pure bits: the streak and the activity series."""

from __future__ import annotations

import unittest
from datetime import date, timedelta

from routes.home import activity_series, streak_days, streak_summary

TODAY = date(2026, 10, 2)


class Streak(unittest.TestCase):
    def test_nothing_studied(self):
        self.assertEqual(streak_days(set(), TODAY), 0)

    def test_counts_back_from_today(self):
        days = {TODAY, TODAY - timedelta(days=1), TODAY - timedelta(days=2)}
        self.assertEqual(streak_days(days, TODAY), 3)

    def test_a_streak_ending_yesterday_still_stands(self):
        days = {TODAY - timedelta(days=1), TODAY - timedelta(days=2)}
        self.assertEqual(streak_days(days, TODAY), 2)

    def test_a_gap_breaks_it(self):
        days = {TODAY, TODAY - timedelta(days=2)}
        self.assertEqual(streak_days(days, TODAY), 1)

    def test_old_study_is_no_streak(self):
        self.assertEqual(streak_days({TODAY - timedelta(days=3)}, TODAY), 0)


class Summary(unittest.TestCase):
    def test_streak_total_today_and_last_week(self):
        today = date(2026, 10, 22)
        days = [today, today, today - timedelta(days=1), today - timedelta(days=5), today - timedelta(days=30)]
        out = streak_summary(days, today)
        self.assertEqual(out["streak_days"], 2)
        self.assertEqual(out["study_days_total"], 4)
        self.assertTrue(out["studied_today"])
        self.assertEqual([d["count"] for d in out["last7"]], [0, 1, 0, 0, 0, 1, 2])
        self.assertEqual(out["last7"][-1]["date"], "2026-10-22")

    def test_not_yet_today(self):
        today = date(2026, 10, 22)
        out = streak_summary([today - timedelta(days=1)], today)
        self.assertEqual(out["streak_days"], 1)
        self.assertFalse(out["studied_today"])


class Activity(unittest.TestCase):
    def test_fourteen_days_oldest_first_with_counts(self):
        series = activity_series([TODAY, TODAY, TODAY - timedelta(days=1)], TODAY)
        self.assertEqual(len(series), 14)
        self.assertEqual(series[-1], {"date": "2026-10-02", "count": 2})
        self.assertEqual(series[-2]["count"], 1)
        self.assertEqual(series[0]["count"], 0)


if __name__ == "__main__":
    unittest.main()
