"""Repeating events (recurrence.py) and the classes Import timetable makes of
a STARS timetable (routes/timetable.py). Pure functions; no database."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

import recurrence
from routes import timetable

SGT = timezone(timedelta(hours=8))


def row(start: datetime, minutes=60, **rule):
    return {
        "event_id": "e1",
        "title": "SC2001 Lecture",
        "starts_at": start.astimezone(timezone.utc).isoformat(),
        "ends_at": (start + timedelta(minutes=minutes)).astimezone(timezone.utc).isoformat(),
        "all_day": False,
        "recurrence": {"freq": "weekly", "interval": 1, "until": None, "tz": "Asia/Singapore", "exceptions": [], **rule}
        if rule is not None
        else None,
    }


def starts(rows):
    return [datetime.fromisoformat(r["starts_at"]).astimezone(SGT) for r in rows]


class ExpandTest(unittest.TestCase):
    def test_a_one_off_event_is_itself(self):
        one = {**row(datetime(2026, 10, 5, 9, tzinfo=SGT)), "recurrence": None}
        out = recurrence.occurrences(one, datetime(2026, 10, 1, tzinfo=SGT), datetime(2026, 10, 8, tzinfo=SGT))
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0]["occurrence_start"])

    def test_weekly_until_and_skipped_days(self):
        lecture = row(datetime(2026, 8, 10, 9, tzinfo=SGT), until="2026-09-07", exceptions=["2026-08-24"])
        out = recurrence.occurrences(lecture, datetime(2026, 8, 1, tzinfo=SGT), datetime(2026, 12, 1, tzinfo=SGT))
        self.assertEqual(
            [d.date() for d in starts(out)],
            [date(2026, 8, 10), date(2026, 8, 17), date(2026, 8, 31), date(2026, 9, 7)],
        )
        self.assertTrue(all(d.hour == 9 for d in starts(out)))
        self.assertEqual(out[1]["occurrence_start"], out[1]["starts_at"])

    def test_a_window_months_later_only_holds_its_own_weeks(self):
        daily = row(datetime(2026, 1, 1, 7, tzinfo=SGT), freq="daily")
        out = recurrence.occurrences(daily, datetime(2026, 11, 2, tzinfo=SGT), datetime(2026, 11, 5, tzinfo=SGT))
        self.assertEqual([d.date() for d in starts(out)], [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)])

    def test_an_occurrence_running_into_the_window_is_in_it(self):
        late = row(datetime(2026, 10, 4, 23, tzinfo=SGT), minutes=120, freq="daily")
        out = recurrence.occurrences(late, datetime(2026, 10, 10, tzinfo=SGT), datetime(2026, 10, 11, tzinfo=SGT))
        self.assertEqual([d.day for d in starts(out)], [9, 10])

    def test_monthly_on_the_31st_skips_short_months(self):
        rent = row(datetime(2027, 1, 31, 8, tzinfo=SGT), freq="monthly")
        out = recurrence.occurrences(rent, datetime(2027, 1, 1, tzinfo=SGT), datetime(2027, 6, 1, tzinfo=SGT))
        self.assertEqual([d.month for d in starts(out)], [1, 3, 5])

    def test_yearly_and_interval(self):
        birthday = row(datetime(2026, 3, 2, 0, tzinfo=SGT), freq="yearly", interval=2)
        out = recurrence.occurrences(birthday, datetime(2026, 1, 1, tzinfo=SGT), datetime(2031, 1, 1, tzinfo=SGT))
        self.assertEqual([d.year for d in starts(out)], [2026, 2028, 2030])

    def test_monthly_is_counted_in_local_time_not_utc(self):
        # 7am on the 1st in Singapore is 11pm on the last day of the month in UTC.
        early = row(datetime(2026, 1, 1, 7, tzinfo=SGT), freq="monthly")
        out = recurrence.occurrences(early, datetime(2026, 1, 1, tzinfo=SGT), datetime(2026, 5, 1, tzinfo=SGT))
        self.assertEqual([(d.month, d.day, d.hour) for d in starts(out)], [(1, 1, 7), (2, 1, 7), (3, 1, 7), (4, 1, 7)])


class CleanTest(unittest.TestCase):
    def test_rejects_nonsense(self):
        for bad in ({"freq": "hourly"}, {"freq": "weekly", "interval": 0}, {"freq": "weekly", "until": "soon"}, "weekly"):
            with self.assertRaises(recurrence.InvalidRecurrence):
                recurrence.clean(bad)

    def test_keeps_stored_exceptions_unless_sent(self):
        stored = {"freq": "weekly", "interval": 1, "until": None, "tz": "Asia/Singapore", "exceptions": ["2026-09-28"]}
        self.assertEqual(recurrence.clean({"freq": "weekly", "interval": 2}, stored)["exceptions"], ["2026-09-28"])
        self.assertEqual(recurrence.clean({"freq": "weekly", "exceptions": []}, stored)["exceptions"], [])

    def test_moving_the_series_moves_its_skipped_days(self):
        rule = {"tz": "Asia/Singapore", "exceptions": ["2026-09-28"]}
        moved = recurrence.shift_exceptions(rule, "2026-08-10T01:00:00+00:00", "2026-08-11T03:00:00+00:00")
        self.assertEqual(moved["exceptions"], ["2026-09-29"])


class GoogleRuleTest(unittest.TestCase):
    def test_rrule_with_until_and_exdate(self):
        lecture = row(datetime(2026, 8, 10, 9, 30, tzinfo=SGT), until="2026-11-09", exceptions=["2026-09-28"])
        self.assertEqual(
            recurrence.to_rrule(lecture),
            [
                "RRULE:FREQ=WEEKLY;UNTIL=20261109T155959Z",
                "EXDATE;TZID=Asia/Singapore:20260928T093000",
            ],
        )

    def test_one_off_has_no_rule(self):
        self.assertEqual(recurrence.to_rrule({**row(datetime(2026, 8, 10, tzinfo=SGT)), "recurrence": None}), [])


# Teaching weeks 1-13 from Monday 10 Aug 2026, recess after week 7.
MONDAYS = {n: date(2026, 8, 10) + timedelta(weeks=n - 1 + (1 if n > 7 else 0)) for n in range(1, 14)}


class TimetableTest(unittest.TestCase):
    def test_clean_class(self):
        item = timetable.clean_class(
            {"course_code": "sc 2001", "class_type": "lab", "day": "Wednesday", "start_time": "0830", "end_time": "10:20", "weeks": [3, 1, 99]}
        )
        self.assertEqual(
            (item["course_code"], item["class_type"], item["day"], item["start_time"], item["end_time"], item["weeks"]),
            ("SC2001", "LAB", "WED", "08:30", "10:20", [1, 3]),
        )
        self.assertEqual(timetable.clean_class({**item, "weeks": []})["weeks"], list(range(1, 14)))
        with self.assertRaises(timetable._Invalid):
            timetable.clean_class({**item, "end_time": "08:00"})

    def test_a_weekly_lecture_skips_recess(self):
        item = timetable.clean_class({"course_code": "SC2001", "class_type": "LEC", "day": "MON", "start_time": "09:30", "end_time": "11:20", "venue": "LT2A"})
        event = timetable.class_event(item, MONDAYS, "Asia/Singapore", "m1")
        self.assertEqual(event["title"], "SC2001 Lecture")
        self.assertEqual(event["type"], "Lecture")
        self.assertEqual(event["origin"], "timetable")
        self.assertEqual(event["starts_at"], "2026-08-10T01:30:00+00:00")
        self.assertEqual(event["recurrence"]["until"], "2026-11-09")
        self.assertEqual(event["recurrence"]["exceptions"], ["2026-09-28"])  # recess week
        occurrences = recurrence.occurrences(event, datetime(2026, 8, 1, tzinfo=SGT), datetime(2026, 12, 1, tzinfo=SGT))
        self.assertEqual(len(occurrences), 13)

    def test_an_odd_week_lab(self):
        item = timetable.clean_class(
            {"course_code": "SC2001", "class_type": "LAB", "day": "THU", "start_time": "14:30", "end_time": "16:20", "weeks": [1, 3, 5, 7, 9, 11, 13]}
        )
        event = timetable.class_event(item, MONDAYS, "Asia/Singapore", None)
        self.assertEqual(event["type"], "Lab")
        occurrences = recurrence.occurrences(event, datetime(2026, 8, 1, tzinfo=SGT), datetime(2026, 12, 1, tzinfo=SGT))
        days = [d.date() for d in starts(occurrences)]
        self.assertEqual(days, [MONDAYS[w] + timedelta(days=3) for w in (1, 3, 5, 7, 9, 11, 13)])


if __name__ == "__main__":
    unittest.main()
