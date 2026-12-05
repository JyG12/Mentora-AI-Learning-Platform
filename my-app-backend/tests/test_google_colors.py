import unittest

from flask import Flask

import google_calendar as gcal
from google_sync import _differs, _keep_app_colour


def app_row(**overrides):
    row = {
        "event_id": "e1",
        "title": "Week 3",
        "starts_at": "2026-09-24T09:00:00+00:00",
        "ends_at": "2026-09-24T10:00:00+00:00",
        "all_day": False,
        "type": "Exam",
        "color_id": None,
    }
    row.update(overrides)
    return row


def google_event(color_id=None):
    event = {
        "id": "g1",
        "summary": "Week 3",
        "start": {"dateTime": "2026-09-24T09:00:00Z"},
        "end": {"dateTime": "2026-09-24T10:00:00Z"},
    }
    if color_id is not None:
        event["colorId"] = color_id
    return event


def mirror(**overrides):
    row = {
        "title": "Week 3",
        "description": None,
        "location": None,
        "starts_at": "2026-09-24T09:00:00+00:00",
        "ends_at": "2026-09-24T10:00:00+00:00",
        "all_day": False,
        "color_id": None,
    }
    row.update(overrides)
    return row


class GoogleColorTests(unittest.TestCase):
    def setUp(self):
        # _zone logs through current_app for an unknown timezone.
        self.ctx = Flask(__name__).app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()

    def test_all_twenty_four_colours_are_allowed(self):
        self.assertEqual(gcal.COLOR_IDS, tuple(str(n) for n in range(1, 25)))
        self.assertEqual(gcal.GOOGLE_COLOR_IDS, tuple(str(n) for n in range(1, 12)))

    def test_to_google_sends_the_colour(self):
        for color_id in gcal.GOOGLE_COLOR_IDS:
            with self.subTest(color_id=color_id):
                self.assertEqual(gcal.to_google(app_row(color_id=color_id), "UTC")["colorId"], color_id)

    def test_to_google_sends_a_colour_google_accepts_for_ours(self):
        for color_id in gcal.APP_COLOR_GOOGLE_FALLBACK:
            with self.subTest(color_id=color_id):
                sent = gcal.to_google(app_row(color_id=color_id), "UTC")["colorId"]
                self.assertIn(sent, gcal.GOOGLE_COLOR_IDS)

    def test_to_google_clears_the_colour_with_null(self):
        # A patch that leaves colorId out keeps Google's old colour.
        body = gcal.to_google(app_row(color_id=None), "UTC")
        self.assertIn("colorId", body)
        self.assertIsNone(body["colorId"])

    def test_to_google_leaves_colour_alone_without_the_column(self):
        row = app_row()
        del row["color_id"]
        self.assertNotIn("colorId", gcal.to_google(row, "UTC"))

    def test_type_never_sets_the_colour(self):
        for event_type in ("Lecture", "Exam", "Deadline"):
            with self.subTest(event_type=event_type):
                self.assertIsNone(gcal.to_google(app_row(type=event_type), "UTC")["colorId"])

    def test_to_row_reads_every_colour(self):
        for color_id in gcal.GOOGLE_COLOR_IDS:
            with self.subTest(color_id=color_id):
                self.assertEqual(gcal.to_row(google_event(color_id), "UTC")["color_id"], color_id)

    def test_to_row_default_or_unknown_colour_is_null(self):
        for color_id in (None, "", "12", "24", "25", "0"):
            with self.subTest(color_id=color_id):
                self.assertIsNone(gcal.to_row(google_event(color_id), "UTC")["color_id"])

    def test_to_row_never_sets_a_type(self):
        self.assertNotIn("type", gcal.to_row(google_event("11"), "UTC"))

    def test_differs_catches_a_colour_change(self):
        self.assertTrue(_differs(mirror(color_id="5"), mirror(color_id="11")))
        self.assertTrue(_differs(mirror(color_id="5"), mirror(color_id=None)))

    def test_differs_ignores_an_unchanged_colour(self):
        # Timestamps spelled the Google way must not count as a change either.
        incoming = mirror(color_id="5", starts_at="2026-09-24T09:00:00Z", ends_at="2026-09-24T10:00:00Z")
        self.assertFalse(_differs(mirror(color_id="5"), incoming))

    def test_our_colour_survives_googles_echo_of_its_stand_in(self):
        for color_id, stand_in in gcal.APP_COLOR_GOOGLE_FALLBACK.items():
            with self.subTest(color_id=color_id):
                incoming = _keep_app_colour(mirror(color_id=color_id), mirror(color_id=stand_in))
                self.assertEqual(incoming["color_id"], color_id)
                self.assertFalse(_differs(mirror(color_id=color_id), incoming))

    def test_a_recolour_in_google_replaces_ours(self):
        # 12 (Radicchio) goes out as 11; anything else coming back is a change.
        for new in ("5", None):
            with self.subTest(new=new):
                incoming = _keep_app_colour(mirror(color_id="12"), mirror(color_id=new))
                self.assertEqual(incoming["color_id"], new)
                self.assertTrue(_differs(mirror(color_id="12"), incoming))

    def test_a_google_colour_is_never_held_back(self):
        incoming = _keep_app_colour(mirror(color_id="5"), mirror(color_id="11"))
        self.assertEqual(incoming["color_id"], "11")


if __name__ == "__main__":
    unittest.main()
