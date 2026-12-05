import unittest
from datetime import date

import progress
import schedule
from routes import home

START = date(2026, 8, 10)  # a Monday: teaching week 1


def state(today, questions=None, quiz=None):
    return progress.build("m1", START, questions or {}, quiz or {}, {}, today)


class QuizStatus(unittest.TestCase):
    def test_passes_at_the_mastery_bar_once_enough_were_answered(self):
        self.assertTrue(progress.quiz_status(12, 5, 0.8)["passed"])
        self.assertFalse(progress.quiz_status(12, 5, 0.79)["passed"])

    def test_a_few_lucky_answers_are_not_a_pass(self):
        self.assertFalse(progress.quiz_status(20, 4, 1.0)["passed"])

    def test_a_short_week_needs_all_of_its_questions(self):
        self.assertTrue(progress.quiz_status(2, 2, 1.0)["passed"])
        self.assertFalse(progress.quiz_status(2, 1, 1.0)["passed"])

    def test_a_week_with_no_questions_is_never_passed(self):
        self.assertFalse(progress.quiz_status(0, 0, None)["passed"])


class BestQuiz(unittest.TestCase):
    def test_the_highest_grade_of_that_weeks_own_quizzes(self):
        best = progress.best_quizzes([
            {"week_from": 3, "week_to": 3, "total": 10, "correct": 6},
            {"week_from": 3, "week_to": None, "total": 10, "correct": 9},
            {"week_from": 3, "week_to": 3, "total": 5, "correct": 2},
            {"week_from": 2, "week_to": 4, "total": 10, "correct": 10},  # several weeks: left out
            {"week_from": None, "week_to": None, "total": 10, "correct": 10},
        ])
        self.assertEqual(best, {3: {"score": 0.9, "attempts": 3}})

    def test_it_rides_on_each_week(self):
        result = state(date(2026, 8, 24), questions={3: 6})
        self.assertIsNone(result["weeks"][2]["best"])
        result = progress.build("m1", START, {3: 6}, {}, {}, date(2026, 8, 24), {3: {"score": 0.8, "attempts": 2}})
        self.assertEqual(result["weeks"][2]["best"], {"score": 0.8, "attempts": 2})


class WeeksBefore(unittest.TestCase):
    def test_counts_finished_teaching_weeks_and_skips_recess(self):
        days = lambda n: date.fromordinal(START.toordinal() + n)  # noqa: E731
        self.assertIsNone(schedule.teaching_weeks_before(None, START))
        self.assertEqual(schedule.teaching_weeks_before(START, days(-1)), 0)
        self.assertEqual(schedule.teaching_weeks_before(START, days(0)), 0)
        self.assertEqual(schedule.teaching_weeks_before(START, days(7)), 1)
        self.assertEqual(schedule.teaching_weeks_before(START, days(7 * 7)), 7)  # recess week
        self.assertEqual(schedule.teaching_weeks_before(START, days(8 * 7)), 7)  # week 8 under way
        self.assertEqual(schedule.teaching_weeks_before(START, days(30 * 7)), 13)


class Behind(unittest.TestCase):
    WEEK_3 = date(2026, 8, 24)

    def test_nothing_is_behind_without_a_semester_start(self):
        result = progress.build("m1", None, {1: 6}, {}, {}, self.WEEK_3)
        self.assertEqual(result["behind"], [])
        self.assertIsNone(result["current_week"])

    def test_finished_weeks_without_a_passed_quiz_are_behind(self):
        result = state(self.WEEK_3, questions={1: 6, 2: 6, 3: 6}, quiz={1: (6, 0.9)})
        self.assertEqual(result["current_week"], 3)
        self.assertEqual(result["behind"], [2])
        self.assertEqual([w["week"] for w in result["weeks"] if w["behind"]], [2])

    def test_a_passed_week_is_not_behind_and_carries_no_teach_back_state(self):
        result = state(self.WEEK_3, questions={1: 6, 2: 6}, quiz={1: (6, 0.9), 2: (6, 0.9)})
        self.assertEqual(result["behind"], [])
        self.assertNotIn("protege", result["weeks"][0])

    def test_a_week_with_nothing_to_quiz_is_never_behind(self):
        self.assertEqual(state(self.WEEK_3)["behind"], [])


class StudyTodos(unittest.TestCase):
    MODULES = {"m1": {"module_code": "IE2001"}}
    SUNDAY = date(2026, 8, 30)

    def todos(self, **kwargs):
        return home.study_todos(self.MODULES, {"m1": state(Behind.WEEK_3, **kwargs)}, self.SUNDAY)

    def test_this_weeks_quiz_stays_until_it_is_passed(self):
        items = self.todos(questions={3: 6}, quiz={3: (6, 0.5)})
        self.assertEqual([i["kind"] for i in items], ["quiz"])
        self.assertEqual(items[0]["detail"], "50% so far, 80% to pass")

    def test_a_passed_quiz_leaves_nothing_to_do(self):
        self.assertEqual(self.todos(questions={3: 6}, quiz={3: (6, 0.9)}), [])

    def test_earlier_weeks_are_one_catch_up_line(self):
        items = self.todos(questions={1: 6, 2: 6})
        self.assertEqual([i["kind"] for i in items], ["catchup"])
        self.assertEqual(items[0]["detail"], "quiz for weeks 1, 2")
        self.assertEqual(items[0]["weeks"], [1, 2])


if __name__ == "__main__":
    unittest.main()
