"""The Protege chat: the app picks the topic, the AI student opens it with a
question, and a topic taught well hands over to the next one."""

import unittest
from datetime import date
from unittest.mock import patch

import fake_supabase
from fake_supabase import FakeSupabase

from app import app
from routes import protege
from routes.protege import next_topic

USER = {"sub": "auth0|student", "email": "student@e.ntu.edu.sg", "email_verified": True}
GOOD = {"understanding": 0.9, "accurate": True, "inaccuracies": [], "gaps": [], "complete": True, "feedback": "Clear."}
SO_SO = {"understanding": 0.5, "accurate": True, "inaccuracies": [], "gaps": ["why heat matters"], "complete": False,
         "feedback": "Say why."}


def topic(name, week):
    return {"topic": name, "teaching_week": week, "mastery": None}


TOPICS = [
    topic("Photolithography", 2),
    topic("Diffusion", 3),
    topic("Thermal oxidation", 5),
    topic("Ion implantation", 6),
    topic("CVD", 8),
    topic("Etching", 9),
]


class NextTopicTests(unittest.TestCase):
    def test_this_weeks_topic_first(self):
        pick = next_topic(TOPICS, 8, {3: 0.45}, [])
        self.assertEqual((pick["topic"], pick["why"]), ("CVD", "This week's topic"))

    def test_then_the_weakest_quizzed_week(self):
        history = [{"topic": "CVD", "status": "complete", "understanding": 0.9}]
        pick = next_topic(TOPICS, 8, {3: 0.45, 5: 0.62, 6: 0.95}, history)
        self.assertEqual((pick["topic"], pick["why"]), ("Diffusion", "Your Week 3 quiz: 45%"))

    def test_then_weeks_not_quizzed_yet_earliest_first(self):
        history = [{"topic": "CVD", "status": "complete", "understanding": 0.9}]
        pick = next_topic(TOPICS, 8, {3: 0.9, 5: 0.9, 6: 0.95}, history)
        self.assertEqual((pick["topic"], pick["why"]), ("Photolithography", "Week 2: not quizzed yet"))

    def test_recent_topics_are_not_asked_again_while_others_remain(self):
        history = [{"topic": "CVD", "status": "abandoned", "understanding": None}]
        self.assertNotEqual(next_topic(TOPICS, 8, {}, history)["topic"], "CVD")
        self.assertEqual(next_topic([topic("CVD", 8)], 8, {}, history)["topic"], "CVD")

    def test_weeks_still_to_come_go_last(self):
        pick = next_topic([topic("Etching", 9), topic("Diffusion", 3)], 8, {3: 0.95}, [])
        self.assertEqual(pick["topic"], "Diffusion")
        self.assertEqual(next_topic([topic("Etching", 9)], 8, {}, [])["why"], "Coming up in Week 9")

    def test_without_a_current_week_the_weakest_quiz_leads(self):
        pick = next_topic(TOPICS, None, {6: 0.3, 3: 0.45}, [])
        self.assertEqual((pick["topic"], pick["why"]), ("Ion implantation", "Your Week 6 quiz: 30%"))

    def test_nothing_to_ask(self):
        self.assertIsNone(next_topic([], 8, {}, []))


class CurrentWeekTests(unittest.TestCase):
    def week(self, start, today, semesters=()):
        db = FakeSupabase({"workspaces": [{"workspace_id": "w1", "start_date": start}]})
        with (
            patch("routes.protege.get_supabase_admin", return_value=db),
            patch("routes.schedule._academic_semesters", return_value=list(semesters)),
            patch("routes.protege.datetime") as clock,
        ):
            clock.now.return_value.date.return_value = today
            return protege._current_week({"workspace_id": "w1"})

    def test_counted_from_week_one_without_a_calendar(self):
        self.assertEqual(self.week("2026-08-10", date(2026, 8, 26)), 3)
        self.assertIsNone(self.week(None, date(2026, 8, 26)))

    def test_the_academic_calendar_wins(self):
        weeks = [
            {"week_type": "teaching", "teaching_week": n, "start_date": date(2026, 8, 3 + 7 * (n - 1)),
             "end_date": date(2026, 8, 9 + 7 * (n - 1))}
            for n in (1, 2, 3, 4)
        ]
        semester = {"semester_id": "s1", "start_date": "2026-08-03", "end_date": "2026-12-01", "weeks": weeks}
        # Week 1 typed as 10 Aug would say week 3 on the 26th; the calendar says 4.
        self.assertEqual(self.week("2026-08-10", date(2026, 8, 26), [semester]), 4)


class ChatRouteTests(unittest.TestCase):
    def setUp(self):
        for p in (
            patch("auth._verify_id_token", return_value=USER),
            patch("ingest.user_module", return_value={"module_id": "m1", "workspace_id": "w1"}),
            patch("ingest.relevant_passages", return_value=[]),
            patch("routes.protege._current_week", return_value=8),
            patch.dict(fake_supabase.ID_KEYS, {"protege_sessions": "session_id"}),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.db = {
            "module_contents": [
                {"content_id": "c1", "module_id": "m1", "content_type": "lecture_notes", "created_at": "2",
                 "topics": ["CVD", "Diffusion"], "topic_weeks": [8, 3]},
            ],
            "topic_mastery": [],
            "user_week_quiz": [{"user_id": USER["sub"], "module_id": "m1", "teaching_week": 3, "attempted": 6,
                                "score": 0.45}],
            "assessments": [],
            "learning_outcomes": [],
            "protege_sessions": [],
        }
        p = patch("routes.protege.get_supabase_admin", return_value=FakeSupabase(self.db))
        p.start()
        self.addCleanup(p.stop)
        self.invigilate = patch("gemini.protege_invigilate").start()
        self.student = patch("gemini.protege_student_turn", return_value="Why does it need heat?").start()
        # Turns go through the group call now, a group of one included.
        self.group = patch("gemini.protege_group_turn", side_effect=lambda own, topic, classmates, lead, *a: [
            {"agent": lead, "name": next(c["name"] for c in classmates if c["id"] == lead),
             "content": "Why does it need heat?"}]).start()
        self.opening = patch("gemini.protege_open_question", side_effect=lambda t, *a: f"Can you explain {t}?").start()
        self.recap = patch("gemini.protege_chat_summary", return_value={
            "intro": "Here's what I learned from you!",
            "topics": [{"topic": "CVD", "points": ["CVD deposits a film from reacting gases.", "Heat drives it."]}],
            "revisit": ["Week 8: why low pressure helps"],
        }).start()
        self.addCleanup(patch.stopall)
        self.client = app.test_client()
        self.headers = {"Authorization": "Bearer t"}

    def post(self, path, body):
        return self.client.post(path, json=body, headers=self.headers)

    def sessions(self):
        return self.db["protege_sessions"]

    def test_the_ai_student_opens_this_weeks_topic(self):
        res = self.post("/api/protege/chat/next", {"module_id": "m1"})
        self.assertEqual(res.status_code, 201, res.json)
        session = res.json["session"]
        self.assertEqual((session["topic"], session["teaching_week"], session["why"]), ("CVD", 8, "This week's topic"))
        self.assertEqual(session["transcript"][0], {"role": "assistant", "content": "Can you explain CVD?",
                                                    "agent": "a1", "name": "Mentora",
                                                    "opening": {"why": "This week's topic",
                                                                "chat_id": session["session_id"],
                                                                "members": ["a1"]}})

    def test_good_answers_close_the_topic_and_open_the_next(self):
        sid = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]["session_id"]
        self.invigilate.return_value = GOOD
        first = self.post("/api/protege/turn", {"session_id": sid, "explanation": "A film from gases."}).json
        self.assertFalse(first["finished"])
        self.assertEqual(first["reply"], "Why does it need heat?")
        # The invigilator sees the AI student's opening question too.
        self.assertEqual(self.invigilate.call_args.args[0][0]["content"], "Can you explain CVD?")

        second = self.post("/api/protege/turn", {"session_id": sid, "explanation": "Heat drives the reaction."}).json
        self.assertTrue(second["finished"])
        self.assertIsNone(second["reply"])
        self.assertEqual(second["session"]["status"], "complete")
        self.assertEqual((second["next"]["topic"], second["next"]["why"]), ("Diffusion", "Your Week 3 quiz: 45%"))
        self.assertEqual(self.opening.call_args.args[3], "CVD")  # bridges from the topic just taught
        self.assertEqual([s["status"] for s in self.sessions()], ["complete", "active"])

    def test_a_struggling_topic_still_moves_on_after_enough_answers(self):
        sid = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]["session_id"]
        self.invigilate.return_value = SO_SO
        for i in range(protege.MAX_TOPIC_TURNS):
            body = self.post("/api/protege/turn", {"session_id": sid, "explanation": f"Try {i}"}).json
        self.assertTrue(body["finished"])
        self.assertEqual(body["session"]["understanding"], 0.5)

    def test_skipping_scores_nothing(self):
        sid = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]["session_id"]
        self.invigilate.return_value = SO_SO
        self.post("/api/protege/turn", {"session_id": sid, "explanation": "Not sure."})
        res = self.post("/api/protege/chat/next", {"module_id": "m1", "skip": True})
        self.assertEqual(res.json["session"]["topic"], "Diffusion")
        self.assertEqual(self.sessions()[0]["status"], "abandoned")
        self.assertIsNone(self.opening.call_args.args[3])  # no "thanks for explaining" after a skip

    def test_new_chat_starts_its_own_and_topics_follow_their_chat(self):
        first = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        self.assertEqual(first["chat_id"], first["session_id"])
        # Answer it well twice: the next topic opens in the same chat.
        self.invigilate.return_value = GOOD
        for text in ("A film from gases.", "Heat drives the reaction."):
            body = self.post("/api/protege/turn", {"session_id": first["session_id"], "explanation": text}).json
        self.assertEqual(body["next"]["chat_id"], first["chat_id"])

        fresh = self.post("/api/protege/chat/next", {"module_id": "m1", "new": True}).json["session"]
        self.assertEqual(fresh["chat_id"], fresh["session_id"])
        self.assertIsNone(self.opening.call_args.args[3])  # no thanks for a topic in another chat

        # An ended chat is not carried on: asking for it just goes on in the live one.
        again = self.post("/api/protege/chat/next", {"module_id": "m1", "chat_id": first["chat_id"]}).json["session"]
        self.assertEqual(again["chat_id"], fresh["chat_id"])

        for row in self.sessions():
            row.setdefault("created_at", row["session_id"])
        chats = self.client.get("/api/protege/chats?module_id=m1", headers=self.headers).json["chats"]
        by_id = {c["chat_id"]: c for c in chats}
        self.assertEqual(by_id[first["chat_id"]]["topics"], 2)
        self.assertFalse(by_id[first["chat_id"]]["active"])
        self.assertEqual(by_id[fresh["chat_id"]]["topics"], 2)
        self.assertTrue(by_id[fresh["chat_id"]]["active"])

        one = self.client.get(f"/api/protege/chat?module_id=m1&chat_id={first['chat_id']}", headers=self.headers).json
        self.assertEqual(len(one["segments"]), 2)
        self.assertTrue(one["ended"])
        current = self.client.get("/api/protege/chat?module_id=m1", headers=self.headers).json
        self.assertEqual(current["chat_id"], fresh["chat_id"])  # the chat with a question waiting
        self.assertFalse(current["ended"])

    def answered_chat(self):
        session = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        self.invigilate.return_value = SO_SO
        self.post("/api/protege/turn", {"session_id": session["session_id"], "explanation": "A film from gases."})
        return session

    def test_ending_a_chat_recaps_its_key_learning_points(self):
        session = self.answered_chat()
        res = self.post("/api/protege/chat/end", {"module_id": "m1"})
        self.assertEqual(res.status_code, 200, res.json)
        summary = res.json["summary"]
        self.assertEqual(summary["intro"], "Here's what I learned from you!")
        [topic] = summary["topics"]
        self.assertEqual((topic["topic"], topic["teaching_week"], topic["understanding"], topic["status"]),
                         ("CVD", 8, 0.5, "complete"))
        self.assertEqual(topic["points"], ["CVD deposits a film from reacting gases.", "Heat drives it."])
        self.assertEqual(summary["revisit"], ["Week 8: why low pressure helps"])
        # The recap is given the whole conversation and its marking.
        given = self.recap.call_args.args[0][0]
        self.assertEqual(given["gaps"], ["why heat matters"])
        self.assertEqual(given["transcript"][1]["content"], "A film from gases.")
        # Stored: opening the chat later shows it without asking the AI again.
        opened = self.client.get(f"/api/protege/chat?module_id=m1&chat_id={session['chat_id']}", headers=self.headers).json
        self.assertTrue(opened["ended"])
        self.assertEqual(opened["summary"], summary)
        self.assertEqual(self.recap.call_count, 1)
        self.assertEqual(self.post("/api/protege/chat/end", {"module_id": "m1"}).status_code, 409)

    def test_a_chat_with_nothing_explained_needs_no_ai_recap(self):
        self.post("/api/protege/chat/next", {"module_id": "m1"})
        summary = self.post("/api/protege/chat/end", {"module_id": "m1"}).json["summary"]
        self.assertEqual(summary["intro"], protege.NOTHING_EXPLAINED)
        self.assertEqual(summary["topics"][0]["status"], "abandoned")
        self.recap.assert_not_called()

    def test_a_chat_left_by_starting_another_gets_its_recap_when_opened(self):
        session = self.answered_chat()
        self.post("/api/protege/chat/next", {"module_id": "m1", "new": True})
        self.recap.assert_not_called()
        opened = self.client.get(f"/api/protege/chat?module_id=m1&chat_id={session['chat_id']}", headers=self.headers).json
        self.assertEqual(opened["summary"]["intro"], "Here's what I learned from you!")

    def test_deleting_a_chat_wipes_its_text_but_keeps_its_scores(self):
        session = self.answered_chat()
        res = self.client.delete(f"/api/protege/chats/{session['chat_id']}?module_id=m1", headers=self.headers)
        self.assertEqual(res.status_code, 200, res.json)
        [row] = [r for r in self.sessions() if r["session_id"] == session["session_id"]]
        self.assertEqual((row["understanding"], row["status"]), (0.5, "complete"))  # still counts towards mastery
        self.assertEqual(row["transcript"][0]["content"], "")
        self.assertNotIn("A film from gases.", str(row["transcript"]))
        chats = self.client.get("/api/protege/chats?module_id=m1", headers=self.headers).json["chats"]
        self.assertEqual(chats, [])
        again = self.client.delete(f"/api/protege/chats/{session['chat_id']}?module_id=m1", headers=self.headers)
        self.assertEqual(again.status_code, 404)

    def test_someone_elses_chat_cannot_be_deleted(self):
        session = self.answered_chat()
        with patch("ingest.user_module", return_value=None):
            res = self.client.delete(f"/api/protege/chats/{session['chat_id']}?module_id=m1", headers=self.headers)
        self.assertEqual(res.status_code, 404)
        self.assertIn("A film from gases.", str(self.sessions()))

    def test_the_chat_list(self):
        segments = [
            {"session_id": "c", "topic": "Etching", "teaching_week": 9, "status": "active", "created_at": "3",
             "updated_at": "3", "transcript": [{"role": "assistant", "content": "?", "opening": {"chat_id": "a"}}]},
            {"session_id": "b", "topic": "Old one", "teaching_week": None, "status": "complete", "created_at": "2",
             "updated_at": "2", "transcript": []},
            {"session_id": "a", "topic": "CVD", "teaching_week": 8, "status": "complete", "created_at": "1",
             "updated_at": "1", "transcript": [{"role": "assistant", "content": "?", "opening": {"chat_id": "a"}}]},
        ]
        chats = protege.chat_list(segments)
        self.assertEqual([(c["chat_id"], c["title"], c["topics"], c["active"]) for c in chats],
                         [("a", "Week 8 · CVD and 1 more", 2, True), ("b", "Old one", 1, False)])

    def test_a_week_without_topics_from_the_notes_uses_its_course_info_topic(self):
        self.db["module_weeks"] = [
            {"module_id": "m1", "teaching_week": 8, "lecture_topic": "Chemical vapour deposition"},  # has a topic already
            {"module_id": "m1", "teaching_week": 9, "lecture_topic": "Etching:   wet and dry"},
        ]
        with patch("routes.protege._current_week", return_value=9):
            session = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        self.assertEqual((session["topic"], session["teaching_week"]), ("Etching: wet and dry", 9))

    def test_nothing_uploaded_yet(self):
        self.db["module_contents"] = []
        res = self.post("/api/protege/chat/next", {"module_id": "m1"})
        self.assertEqual(res.status_code, 409)


if __name__ == "__main__":
    unittest.main()
