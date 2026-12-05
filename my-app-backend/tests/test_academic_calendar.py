from datetime import date
import unittest

from academic_calendar import clean_calendar, expand_periods, pick_semester, resolve_assessment, short_name

# NTU AY2026/27 Semester 1 as the calendar states it: periods, not weeks.
SEM1_PERIODS = [
    {"label": "Teaching Weeks 1-7", "week_type": "teaching", "first_teaching_week": 1,
     "last_teaching_week": 7, "start_date": "2026-08-10", "end_date": "2026-09-27"},
    {"label": "Recess Week", "week_type": "recess", "start_date": "2026-09-28", "end_date": "2026-10-04"},
    {"label": "Teaching Weeks 8-13", "week_type": "teaching", "first_teaching_week": 8,
     "last_teaching_week": 13, "start_date": "2026-10-05", "end_date": "2026-11-15"},
    {"label": "Revision Week", "week_type": "revision", "start_date": "2026-11-16", "end_date": "2026-11-22"},
    {"label": "Examinations", "week_type": "exam", "start_date": "2026-11-23", "end_date": "2026-12-05"},
]


class ExpandPeriodsTests(unittest.TestCase):
    def test_periods_become_numbered_weeks(self):
        weeks, warnings = expand_periods(SEM1_PERIODS)
        self.assertEqual(warnings, [])
        labels = [w["label"] for w in weeks]
        self.assertEqual(labels[:8], [f"Week {n}" for n in range(1, 8)] + ["Recess Week"])
        self.assertEqual(labels[-3:], ["Revision Week", "Exam Week 1", "Exam Week 2"])
        week7 = next(w for w in weeks if w["teaching_week"] == 7)
        self.assertEqual((week7["start_date"], week7["end_date"]), (date(2026, 9, 21), date(2026, 9, 27)))
        week8 = next(w for w in weeks if w["teaching_week"] == 8)
        self.assertEqual(week8["start_date"], date(2026, 10, 5))
        # The second exam week ends where the exams end, not a full week later.
        self.assertEqual(weeks[-1]["end_date"], date(2026, 12, 5))
        self.assertEqual([w["position"] for w in weeks], list(range(1, len(weeks) + 1)))

    def test_week_zero_and_order_independence(self):
        periods = list(reversed(SEM1_PERIODS)) + [
            {"label": "Week 0", "week_type": "orientation", "first_teaching_week": 0,
             "last_teaching_week": 0, "start_date": "2026-08-03", "end_date": "2026-08-09"},
        ]
        weeks, _ = expand_periods(periods)
        self.assertEqual(weeks[0]["label"], "Week 0")
        self.assertEqual(weeks[0]["teaching_week"], 0)
        self.assertEqual(weeks[1]["label"], "Week 1")

    def test_week_numbers_win_over_a_misread_end_date(self):
        periods = [dict(SEM1_PERIODS[0], end_date="2026-10-04")]  # 8 weeks of dates for weeks 1-7
        weeks, warnings = expand_periods(periods)
        self.assertEqual([w["teaching_week"] for w in weeks], list(range(1, 8)))
        self.assertEqual(weeks[-1]["end_date"], date(2026, 9, 27))
        self.assertTrue(any("names 7 week(s)" in w for w in warnings))

    def test_bad_and_overlapping_periods_are_reported(self):
        periods = SEM1_PERIODS + [
            {"label": "Broken", "week_type": "teaching", "start_date": "soon", "end_date": "later"},
            {"label": "Again", "week_type": "recess", "start_date": "2026-09-30", "end_date": "2026-10-02"},
            {"label": "Vacation", "week_type": "vacation", "start_date": "2026-12-06", "end_date": "2027-01-10"},
        ]
        weeks, warnings = expand_periods(periods)
        self.assertEqual(sum(1 for w in weeks if w["week_type"] == "recess"), 1)
        self.assertTrue(any("Broken" in w for w in warnings))
        self.assertTrue(any("overlaps" in w for w in warnings))
        self.assertFalse(any(w["label"] == "Vacation" for w in weeks))

    def test_missing_teaching_weeks_are_reported(self):
        _, warnings = expand_periods(SEM1_PERIODS[:2])
        self.assertTrue(any("8, 9, 10, 11, 12, 13" in w for w in warnings))


class CleanCalendarTests(unittest.TestCase):
    def test_semesters_and_holidays(self):
        raw = {
            "institution": "NTU",
            "academic_year": "2026/2027",
            "semesters": [
                {"name": "Semester 1", "periods": SEM1_PERIODS},
                {"name": "semester 1", "periods": SEM1_PERIODS},  # duplicate name
                {"name": "Special Term", "periods": []},
            ],
            "holidays": [
                {"name": "Deepavali", "date": "2026-11-08"},
                {"name": "Christmas Day", "date": "2026-12-25"},  # vacation: dropped
                {"name": "Deepavali", "date": "2026-11-08"},
            ],
        }
        semesters, warnings = clean_calendar(raw)
        self.assertEqual([s["name"] for s in semesters], ["Semester 1"])
        sem = semesters[0]
        self.assertEqual((sem["start_date"], sem["end_date"]), (date(2026, 8, 10), date(2026, 12, 5)))
        self.assertEqual(sem["holidays"], [{"name": "Deepavali", "date": date(2026, 11, 8)}])
        self.assertTrue(any("Special Term" in w for w in warnings))


class ShortNameTests(unittest.TestCase):
    def test_short_names(self):
        self.assertEqual(short_name("2026/2027", "Semester 1"), "AY26/27 S1")
        self.assertEqual(short_name("AY2026-27", "Semester 2"), "AY26/27 S2")
        self.assertEqual(short_name("2026/27", "Special Term II"), "AY26/27 ST2")
        self.assertEqual(short_name("2026/2027", "Bridging Term"), "AY26/27 Bridging Term")


class PickSemesterTests(unittest.TestCase):
    SEMS = [
        {"name": "S1", "start_date": "2026-08-10", "end_date": "2026-12-05"},
        {"name": "S2", "start_date": "2027-01-11", "end_date": "2027-05-08"},
    ]

    def test_current_next_and_last(self):
        self.assertEqual(pick_semester(self.SEMS, date(2026, 10, 7))["name"], "S1")
        self.assertEqual(pick_semester(self.SEMS, date(2026, 12, 20))["name"], "S2")
        self.assertEqual(pick_semester(self.SEMS, date(2027, 6, 1))["name"], "S2")
        self.assertIsNone(pick_semester([], date(2026, 10, 7)))


class ResolveAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.weeks, _ = expand_periods(SEM1_PERIODS)

    def test_week_number_becomes_that_weeks_dates(self):
        result = resolve_assessment({"teaching_week": 9, "kind": "quiz"}, self.weeks)
        self.assertEqual(result["precision"], "week")
        self.assertEqual((result["start_date"], result["end_date"]), (date(2026, 10, 12), date(2026, 10, 18)))
        self.assertEqual(result["when"], "Week 9")

    def test_week_range(self):
        result = resolve_assessment({"teaching_week": 10, "teaching_week_end": 13}, self.weeks)
        self.assertEqual(result["precision"], "weeks")
        self.assertEqual((result["start_date"], result["end_date"]), (date(2026, 10, 19), date(2026, 11, 15)))
        self.assertEqual(result["when"], "Week 10-13")

    def test_exact_date_wins(self):
        result = resolve_assessment({"teaching_week": 7, "due_date": "2026-09-24"}, self.weeks)
        self.assertEqual(result["precision"], "day")
        self.assertEqual(result["start_date"], date(2026, 9, 24))

    def test_final_without_week_falls_in_exam_period(self):
        result = resolve_assessment({"kind": "final"}, self.weeks)
        self.assertEqual(result["precision"], "exam_period")
        self.assertEqual((result["start_date"], result["end_date"]), (date(2026, 11, 23), date(2026, 12, 5)))

    def test_no_calendar_leaves_it_unscheduled(self):
        result = resolve_assessment({"teaching_week": 7}, [])
        self.assertEqual(result, {"start_date": None, "end_date": None, "precision": "unscheduled", "when": "Week 7"})


if __name__ == "__main__":
    unittest.main()
