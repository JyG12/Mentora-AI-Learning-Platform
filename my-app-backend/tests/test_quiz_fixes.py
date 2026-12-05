"""Pure helpers behind the quiz fixes: shuffling MCQ options, and which
teaching week a day falls in (the weekly to-do list's "this week's quiz").

No database, no Gemini.
"""

from __future__ import annotations

import random
import unittest
from collections import Counter
from datetime import date, timedelta

import gemini
import schedule
from gemini import shuffle_options


class ShuffleOptionsTest(unittest.TestCase):
    def test_correct_option_follows_the_shuffle(self):
        options = ["right", "wrong 1", "wrong 2", "wrong 3"]
        for seed in range(50):
            shuffled, answer = shuffle_options(options, 0, random.Random(seed))
            self.assertEqual(sorted(shuffled), sorted(options))
            self.assertEqual(shuffled[answer], "right")

    def test_correct_position_is_spread_across_all_slots(self):
        # The bug: the model put the answer in slot 2 or 3 almost every time.
        options = ["a", "b", "c", "d"]
        positions = Counter(shuffle_options(options, 1, random.Random(seed))[1] for seed in range(400))
        self.assertEqual(set(positions), {0, 1, 2, 3})
        self.assertTrue(all(n > 50 for n in positions.values()), positions)

    def test_same_seed_gives_the_same_order(self):
        # Stored questions are shuffled with their id as the seed, so the
        # answer key must not move between page loads.
        options = ["a", "b", "c", "d"]
        self.assertEqual(
            shuffle_options(options, 2, random.Random("question-id")),
            shuffle_options(options, 2, random.Random("question-id")),
        )


class TeachingWeekOnTest(unittest.TestCase):
    START = date(2026, 8, 10)  # a Monday

    def test_round_trips_with_week_due_date(self):
        for week in range(1, schedule.TEACHING_WEEKS + 1):
            friday = schedule.week_due_date(self.START, week)
            self.assertEqual(schedule.teaching_week_on(self.START, friday), week)

    def test_recess_week_and_outside_the_term_are_none(self):
        recess = self.START + timedelta(weeks=schedule.RECESS_AFTER_WEEK)
        self.assertIsNone(schedule.teaching_week_on(self.START, recess))
        self.assertIsNone(schedule.teaching_week_on(self.START, self.START - timedelta(days=1)))
        self.assertIsNone(schedule.teaching_week_on(self.START, self.START + timedelta(weeks=20)))
        self.assertIsNone(schedule.teaching_week_on(None, self.START))

    def test_week_after_recess_is_eight(self):
        after = self.START + timedelta(weeks=schedule.RECESS_AFTER_WEEK + 1)
        self.assertEqual(schedule.teaching_week_on(self.START, after), schedule.RECESS_AFTER_WEEK + 1)


class DeckPromptTest(unittest.TestCase):
    def test_asks_for_a_bank_big_enough_to_vary_a_ten_question_quiz(self):
        self.assertIn("12-15 multiple-choice questions", gemini.SYNTH_PROMPT)

    def test_options_must_survive_being_reordered(self):
        for phrase in ("all of the above", "none of the above", "letter or position"):
            self.assertIn(phrase, gemini.SYNTH_PROMPT)


if __name__ == "__main__":
    unittest.main()
