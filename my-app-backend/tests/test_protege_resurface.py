import unittest
from unittest.mock import patch

import fake_supabase
from fake_supabase import FakeSupabase

from app import app
from routes.protege import own_turns, pick_resurface_topic, ready_to_resurface

USER = {"sub": "auth0|student", "email": "student@e.ntu.edu.sg", "email_verified": True}
GOOD = {"understanding": 0.9, "accurate": True, "inaccuracies": [], "gaps": [], "complete": True, "feedback": "Clear."}
SO_SO = {"understanding": 0.5, "accurate": True, "inaccuracies": [], "gaps": ["why heat matters"], "complete": False,
         "feedback": "Say why."}


def topic(name, week, mastery):
    return {"topic": name, "teaching_week": week, "mastery": mastery}


class PickingTests(unittest.TestCase):
    TOPICS = [
        topic("Ion implantation", 6, 0.9),  # mastered: never brought back
        topic("Thermal oxidation", 5, 0.62),
        topic("Diffusion", 3, 0.45),
        topic("Photolithography", 2, None),  # never practised
        topic("Etching", 9, 0.3),  # a later week: not "earlier"
        topic("CVD", 8, None),
    ]

    def test_weakest_earlier_topic_first_then_never_practised(self):
        self.assertEqual(pick_resurface_topic(self.TOPICS, "CVD", 8)["topic"], "Diffusion")
        no_scored = [t for t in self.TOPICS if t["topic"] not in ("Diffusion", "Thermal oxidation")]
        self.assertEqual(pick_resurface_topic(no_scored, "CVD", 8)["topic"], "Photolithography")

    def test_nothing_to_bring_back(self):
        self.assertIsNone(pick_resurface_topic([topic("Ion implantation", 6, 0.9)], "CVD", 8))
        self.assertIsNone(pick_resurface_topic([topic("Diffusion", 3, 0.45)], "Diffusion", 3))
        self.assertIsNone(pick_resurface_topic([topic("Notes", None, 0.1)], "CVD", 8))

    def test_unknown_week_allows_any_other_week(self):
        self.assertEqual(pick_resurface_topic(self.TOPICS, "CVD", None)["topic"], "Etching")

    def test_only_when_it_is_going_well(self):
        self.assertFalse(ready_to_resurface(1, GOOD, None))  # too early
        self.assertTrue(ready_to_resurface(2, GOOD, None))
        self.assertFalse(ready_to_resurface(3, SO_SO, None))  # struggling
        self.assertTrue(ready_to_resurface(2, dict(SO_SO, understanding=0.85, gaps=[]), None))
        self.assertFalse(ready_to_resurface(2, dict(SO_SO, understanding=0.85, gaps=[], accurate=False), None))
        self.assertFalse(ready_to_resurface(5, GOOD, {"status": "done"}))  # once per session

    def test_own_turns_skip_the_detour(self):
        t = [{"content": c} for c in "abcdef"]
        self.assertEqual([m["content"] for m in own_turns(t, {"start": 2, "end": 4})], list("abef"))
        self.assertEqual([m["content"] for m in own_turns(t, {"start": 4})], list("abcd"))
        self.assertEqual(own_turns(t, None), t)


class ResurfaceFlowTests(unittest.TestCase):
    """A Week 8 CVD teach-back that brings back Week 3 Diffusion (45%)."""

    def setUp(self):
        for p in (
            patch("auth._verify_id_token", return_value=USER),
            patch("ingest.user_module", return_value={"module_id": "m1"}),
            patch("ingest.relevant_passages", return_value=[]),
            patch.dict(fake_supabase.ID_KEYS, {"protege_sessions": "session_id"}),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.db = {
            "module_contents": [
                {"content_id": "c1", "module_id": "m1", "content_type": "lecture_notes", "created_at": "2",
                 "topics": ["CVD", "Diffusion", "Thermal oxidation", "Ion implantation"], "topic_weeks": [8, 3, 5, 6]},
            ],
            "topic_mastery": [
                {"user_id": USER["sub"], "module_id": "m1", "teaching_week": 3, "mastery": 0.45},
                {"user_id": USER["sub"], "module_id": "m1", "teaching_week": 5, "mastery": 0.62},
                {"user_id": USER["sub"], "module_id": "m1", "teaching_week": 6, "mastery": 0.9},
            ],
            "assessments": [],
            "learning_outcomes": [],
            "protege_sessions": [
                {"session_id": "s1", "user_id": USER["sub"], "module_id": "m1", "topic": "CVD", "teaching_week": 8,
                 "transcript": [], "understanding": None, "gaps": [], "inaccuracies": [], "feedback": None,
                 "status": "active", "resurface": None, "resurfaced_from": None},
            ],
        }
        fake = FakeSupabase(self.db)
        p = patch("routes.protege.get_supabase_admin", return_value=fake)
        p.start()
        self.addCleanup(p.stop)
        self.invigilate = patch("gemini.protege_invigilate").start()
        self.student = patch("gemini.protege_student_turn", return_value="Why does it need heat?").start()
        # Turns go through the group call now, a group of one included.
        self.group = patch("gemini.protege_group_turn", side_effect=lambda own, topic, classmates, lead, *a: [
            {"agent": lead, "name": next(c["name"] for c in classmates if c["id"] == lead),
             "content": "Why does it need heat?"}]).start()
        self.resurface_q = patch("gemini.protege_resurface_question",
                                 return_value="Wait, is that the diffusion thing from week 3?").start()
        self.addCleanup(patch.stopall)
        self.client = app.test_client()
        self.headers = {"Authorization": "Bearer t"}

    def turn(self, text, verdict):
        self.invigilate.return_value = verdict
        res = self.client.post("/api/protege/turn", json={"session_id": "s1", "explanation": text}, headers=self.headers)
        self.assertEqual(res.status_code, 200, res.json)
        return res.json

    def parent(self):
        return next(s for s in self.db["protege_sessions"] if s["session_id"] == "s1")

    def saved(self):
        return [s for s in self.db["protege_sessions"] if s.get("resurfaced_from") == "s1"]

    def test_a_session_already_in_a_detour_finishes_it(self):
        """Detours are no longer started (the chat's next_topic brings weak
        weeks back instead), but one begun before keeps being marked against
        the earlier topic and is filed under its week."""
        session = self.parent()
        session["transcript"] = [
            {"role": "user", "content": "CVD deposits a film from gases."},
            {"role": "assistant", "content": "Wait, is that the diffusion thing from week 3?",
             "resurface": {"topic": "Diffusion", "teaching_week": 3}},
        ]
        session["understanding"] = 0.9
        session["resurface"] = {"topic": "Diffusion", "teaching_week": 3, "mastery_before": 0.45,
                                "status": "active", "start": 1, "turns": 0}

        body = self.turn("Dopants move from high to low concentration.", SO_SO)
        self.assertEqual(self.invigilate.call_args.args[1], "Diffusion")
        self.assertEqual(body["session"]["resurface"]["status"], "active")
        body = self.turn("Hotter means atoms diffuse faster and deeper.", GOOD)
        self.assertEqual(body["session"]["resurface"]["status"], "done")
        [record] = self.saved()
        self.assertEqual((record["topic"], record["teaching_week"], record["status"], record["understanding"]),
                         ("Diffusion", 3, "complete", 0.9))
        self.assertEqual(self.parent()["understanding"], 0.9)  # CVD's score untouched

    def test_no_new_detour_is_started(self):
        self.turn("CVD deposits a film from gases.", SO_SO)
        self.turn("The wafer is heated so the gases react on the surface.", SO_SO)
        self.resurface_q.assert_not_called()
        self.assertIsNone(self.parent()["resurface"])

    def start_detour(self):
        self.turn("CVD deposits a film from gases.", GOOD)

    def test_asked_but_never_answered_saves_nothing(self):
        self.start_detour()
        self.client.post("/api/protege/end", json={"session_id": "s1"}, headers=self.headers)
        self.assertEqual(self.saved(), [])

    def test_no_weak_earlier_topic_means_no_detour(self):
        for row in self.db["topic_mastery"]:
            row["mastery"] = 0.9
        self.start_detour()
        self.resurface_q.assert_not_called()
        self.assertIsNone(self.parent()["resurface"])


if __name__ == "__main__":
    unittest.main()
