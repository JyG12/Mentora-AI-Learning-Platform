"""Mentora AI chat settings and a group of classmates (MENTORA_SETTINGS.md)."""

import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import fake_supabase
from fake_supabase import FakeQuery, FakeSupabase

import gemini
from app import app
from routes import protege
from routes.protege import DEFAULT_SETTINGS, SettingsError, active_classmates, lead_of, merge_settings

USER = {"sub": "auth0|student", "email": "student@e.ntu.edu.sg", "email_verified": True}
SO_SO = {"understanding": 0.5, "accurate": True, "inaccuracies": [], "gaps": ["why heat matters"], "complete": False,
         "feedback": "Say why."}


def classmates(n=3):
    return deepcopy(DEFAULT_SETTINGS["classmates"][:n])


class MergeSettingsTests(unittest.TestCase):
    def field_of(self, patch_):
        with self.assertRaises(SettingsError) as caught:
            merge_settings(DEFAULT_SETTINGS, patch_)
        return caught.exception.field

    def test_partial_top_level_update(self):
        merged = merge_settings(DEFAULT_SETTINGS, {"agents": 3, "creativity": 0.34})
        self.assertEqual((merged["agents"], merged["creativity"], merged["turns_per_topic"]), (3, 0.3, 6))
        self.assertEqual(merged["classmates"], DEFAULT_SETTINGS["classmates"])
        self.assertEqual(DEFAULT_SETTINGS["agents"], 1)  # the defaults are not touched

    def test_partial_classmate_update_by_id(self):
        merged = merge_settings(DEFAULT_SETTINGS, {"classmates": [{"id": "a2", "personality": "devil", "name": " Sammy "}]})
        a2 = merged["classmates"][1]
        self.assertEqual((a2["personality"], a2["name"], a2["length"]), ("devil", "Sammy", 2))
        self.assertEqual(merged["classmates"][0], DEFAULT_SETTINGS["classmates"][0])

    def test_unknown_keys_and_ids(self):
        self.assertEqual(self.field_of({"agent": 2}), "agent")
        self.assertEqual(self.field_of({"classmates": [{"id": "a2", "mood": "happy"}]}), "classmates.a2.mood")
        self.assertEqual(self.field_of({"classmates": [{"id": "a4", "name": "Zed"}]}), "classmates")  # capped at 3
        self.assertEqual(self.field_of({"classmates": [{"name": "Zed"}]}), "classmates")
        self.assertEqual(self.field_of({"classmates": {"id": "a2"}}), "classmates")
        self.assertEqual(self.field_of(["agents"]), "settings")

    def test_booleans_are_not_numbers(self):
        self.assertEqual(self.field_of({"agents": True}), "agents")
        self.assertEqual(self.field_of({"creativity": False}), "creativity")
        self.assertEqual(self.field_of({"classmates": [{"id": "a1", "length": True}]}), "classmates.a1.length")

    def test_out_of_range_and_non_integer(self):
        for bad in ({"agents": 0}, {"agents": 4}, {"agents": 2.5}, {"agents": "2"}, {"agents": None}):
            self.assertEqual(self.field_of(bad), "agents", bad)
        self.assertEqual(merge_settings(DEFAULT_SETTINGS, {"agents": 2.0})["agents"], 2)
        self.assertEqual(self.field_of({"creativity": 1.1}), "creativity")
        self.assertEqual(self.field_of({"creativity": "high"}), "creativity")
        self.assertEqual(self.field_of({"turns_per_topic": 1}), "turns_per_topic")
        self.assertEqual(self.field_of({"turns_per_topic": 11}), "turns_per_topic")
        self.assertEqual(self.field_of({"classmates": [{"id": "a3", "challenge": 4}]}), "classmates.a3.challenge")

    def test_unknown_personality(self):
        self.assertEqual(self.field_of({"classmates": [{"id": "a2", "personality": "grumpy"}]}),
                         "classmates.a2.personality")

    def test_bad_names(self):
        for bad in ("", "   ", "x" * 21, "Sam!", "<b>", "Student", " me ", "YOU", 7, None):
            self.assertEqual(self.field_of({"classmates": [{"id": "a2", "name": bad}]}), "classmates.a2.name", bad)
        for good in ("O'Neil", "Mary-Jane", "R2 D2", "Zoë", "x" * 20):
            merge_settings(DEFAULT_SETTINGS, {"classmates": [{"id": "a2", "name": good}]})

    def test_duplicate_names_point_at_the_one_renamed(self):
        self.assertEqual(self.field_of({"classmates": [{"id": "a3", "name": "sam"}]}), "classmates.a3.name")
        self.assertEqual(self.field_of({"classmates": [{"id": "a1", "name": "PRIYA"}]}), "classmates.a1.name")
        # Swapping two names in one update is fine.
        merged = merge_settings(DEFAULT_SETTINGS, {"classmates": [{"id": "a2", "name": "Priya"}, {"id": "a3", "name": "Sam"}]})
        self.assertEqual([c["name"] for c in merged["classmates"]], ["Mentora", "Priya", "Sam"])

    def test_lowering_then_raising_agents_keeps_the_others(self):
        custom = merge_settings(DEFAULT_SETTINGS, {"agents": 3, "classmates": [
            {"id": "a2", "name": "Ada", "personality": "beginner"}, {"id": "a3", "length": 3}]})
        down = merge_settings(custom, {"agents": 1})
        self.assertEqual([c["id"] for c in active_classmates(down)], ["a1"])
        up = merge_settings(down, {"agents": 3})
        self.assertEqual(up["classmates"], custom["classmates"])
        self.assertEqual(len(active_classmates(up)), 3)


class LoadSettingsTests(unittest.TestCase):
    def load(self, rows):
        db = FakeSupabase({"protege_settings": rows})
        with app.app_context(), patch("routes.protege.get_supabase_admin", return_value=db):
            return protege.load_settings(USER["sub"], "m1")

    def row(self, settings):
        return {"user_id": USER["sub"], "module_id": "m1", "settings": settings}

    def test_no_row_gives_the_defaults(self):
        self.assertEqual(self.load([]), DEFAULT_SETTINGS)

    def test_a_partial_row_merges_over_the_defaults(self):
        got = self.load([self.row({"agents": 2, "classmates": [{"id": "a2", "name": "Sid"}]})])
        self.assertEqual((got["agents"], got["creativity"], got["classmates"][1]["name"]), (2, 0.7, "Sid"))
        self.assertEqual(len(got["classmates"]), 3)

    def test_a_row_from_when_groups_had_four_loads_as_three(self):
        got = self.load([self.row({"agents": 4, "classmates": [
            {"id": "a2", "name": "Sid"}, {"id": "a4", "name": "Leo", "personality": "connector"}]})])
        self.assertEqual((got["agents"], [c["id"] for c in got["classmates"]]), (3, ["a1", "a2", "a3"]))
        self.assertEqual(got["classmates"][1]["name"], "Sid")  # the rest of the row is kept

    def test_an_invalid_row_falls_back_to_the_defaults(self):
        with self.assertLogs(app.logger, "WARNING"):
            self.assertEqual(self.load([self.row({"agents": 9})]), DEFAULT_SETTINGS)
        with self.assertLogs(app.logger, "WARNING"):
            self.assertEqual(self.load([self.row({"classmates": [{"id": "a1", "personality": "gone"}]})]),
                             DEFAULT_SETTINGS)

    def test_the_chat_goes_on_if_the_settings_cannot_be_read(self):
        with app.app_context(), patch("routes.protege.get_supabase_admin", side_effect=RuntimeError("no table")):
            with self.assertLogs(app.logger, "ERROR"):
                self.assertEqual(protege._chat_settings(USER["sub"], "m1"), DEFAULT_SETTINGS)


class TidyGroupTests(unittest.TestCase):
    def tidy(self, messages, lead="a2", n=3):
        return gemini._tidy_group([gemini.GroupMessage(**m) for m in messages], classmates(n), lead)

    def test_cleans_up_what_the_model_wrote(self):
        got = self.tidy([
            {"agent": "a3", "content": "Priya: And what are the units?"},
            {"agent": "a9", "content": "Who am I?"},
            {"agent": "a2", "content": "**Sam (LEAD):** But why?"},
            {"agent": "a3", "content": "Me again."},
            {"agent": "a1", "content": "   "},
        ])
        self.assertEqual(got, [
            {"agent": "a2", "name": "Sam", "content": "But why?"},
            {"agent": "a3", "name": "Priya", "content": "And what are the units?"},
        ])

    def test_transcript_style_labels_are_stripped_but_not_words(self):
        got = self.tidy([{"agent": "a2", "content": "AI STUDENT Sam (learning): Hm?"}])
        self.assertEqual(got[0]["content"], "Hm?")
        got = self.tidy([{"agent": "a2", "content": "Samples matter: why?"}])
        self.assertEqual(got[0]["content"], "Samples matter: why?")

    def test_no_lead_message_is_an_error(self):
        with self.assertRaises(gemini.GeminiError) as caught:
            self.tidy([{"agent": "a3", "content": "Hi"}])
        self.assertEqual(caught.exception.status, 502)

    def test_describe(self):
        line = gemini._describe(classmates()[1], lead=True)
        self.assertEqual(line, "- a2 Sam (LEAD): Politely sceptical. Asks why something is true, for evidence, "
                               "or about an edge case. Messages 15-70 words.")
        tough = dict(classmates()[0], challenge=3, length=1)
        self.assertIn("does not accept vague ones. Messages 10-35 words.", gemini._describe(tough))

    def test_transcript_uses_the_snapshot_name(self):
        text = gemini._transcript([
            {"role": "assistant", "content": "Hi?"},
            {"role": "user", "content": "Well..."},
            {"role": "assistant", "content": "Why?", "agent": "a2", "name": "Sam"},
        ])
        self.assertEqual(text.splitlines(), ["AI STUDENT (learning): Hi?", "STUDENT (teaching): Well...",
                                             "AI STUDENT Sam (learning): Why?"])


class RouteBase(unittest.TestCase):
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
            "user_week_quiz": [],
            "assessments": [],
            "learning_outcomes": [],
            "protege_sessions": [],
            "protege_settings": [],
        }
        p = patch("routes.protege.get_supabase_admin", return_value=FakeSupabase(self.db))
        p.start()
        self.addCleanup(p.stop)
        self.client = app.test_client()
        self.headers = {"Authorization": "Bearer t"}

    def save(self, settings):
        self.db["protege_settings"] = [{"user_id": USER["sub"], "module_id": "m1", "settings": settings}]

    def post(self, path, body):
        return self.client.post(path, json=body, headers=self.headers)


class SettingsRouteTests(RouteBase):
    def get(self, module="m1"):
        return self.client.get(f"/api/protege/settings?module_id={module}", headers=self.headers)

    def patch_(self, settings, module="m1"):
        return self.client.patch("/api/protege/settings", json={"module_id": module, "settings": settings},
                                 headers=self.headers)

    def test_needs_a_token(self):
        for method in ("GET", "PATCH", "DELETE"):
            self.assertEqual(self.client.open("/api/protege/settings?module_id=m1", method=method).status_code, 401)

    def test_get_gives_defaults_and_the_catalogue_without_prompts(self):
        res = self.get()
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual(res.headers["Cache-Control"], "no-store")
        body = res.json
        self.assertEqual(body["settings"], DEFAULT_SETTINGS)
        self.assertEqual(body["defaults"], DEFAULT_SETTINGS)
        self.assertEqual(body["limits"], {"agents": [1, 3], "creativity": [0, 1], "turns_per_topic": [2, 10],
                                          "name_max": 20})
        catalogue = body["catalogue"]
        self.assertNotIn("prompt", json.dumps(catalogue))
        self.assertEqual([p["id"] for p in catalogue["personalities"]],
                         ["curious", "sceptic", "precise", "connector", "beginner", "devil"])
        self.assertEqual(catalogue["lengths"][1], {"id": 2, "label": "Normal"})
        self.assertEqual(catalogue["personalities"][1]["intro"], "Fair warning: I'll keep asking why until I'm convinced.")
        self.assertEqual(catalogue["challenges"][0]["label"], "Gentle")
        self.assertEqual(catalogue["creativity"][1], {"max": 0.75, "label": "Balanced"})

    def test_patch_upserts_one_row(self):
        res = self.patch_({"agents": 3})
        self.assertEqual(res.status_code, 200, res.json)
        res = self.patch_({"classmates": [{"id": "a3", "personality": "devil"}]})
        self.assertEqual((res.json["settings"]["agents"], res.json["settings"]["classmates"][2]["personality"]),
                         (3, "devil"))
        [row] = self.db["protege_settings"]
        self.assertEqual((row["user_id"], row["module_id"], row["settings"]["agents"]), (USER["sub"], "m1", 3))
        self.assertIn("updated_at", row)
        self.assertEqual(self.get().json["settings"], res.json["settings"])

    def test_patch_errors(self):
        res = self.patch_({"classmates": [{"id": "a2", "name": "Student"}]})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json["field"], "classmates.a2.name")
        self.assertEqual(self.db["protege_settings"], [])
        res = self.client.patch("/api/protege/settings", json={"module_id": "m1"}, headers=self.headers)
        self.assertEqual((res.status_code, "field" in res.json), (400, False))
        with patch.object(FakeQuery, "upsert", side_effect=RuntimeError("down")):
            self.assertEqual(self.patch_({"agents": 2}).status_code, 502)

    def test_someone_elses_module(self):
        with patch("ingest.user_module", return_value=None):
            self.assertEqual(self.get().status_code, 404)
            self.assertEqual(self.patch_({"agents": 2}).status_code, 404)
            res = self.client.delete("/api/protege/settings?module_id=m1", headers=self.headers)
            self.assertEqual(res.status_code, 404)
        self.assertEqual(self.db["protege_settings"], [])

    def test_reset(self):
        self.patch_({"agents": 4, "creativity": 1.0})
        res = self.client.delete("/api/protege/settings?module_id=m1", headers=self.headers)
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual(res.json["settings"], DEFAULT_SETTINGS)
        self.assertEqual(self.db["protege_settings"], [])


class FakeModels:
    """Stands in for client.models: records every call's config and answers
    by what is asked for."""

    def __init__(self, invigilator, group, opening):
        self.calls, self.invigilator, self.group, self.opening = [], invigilator, group, opening

    def generate_content(self, model, contents, config):
        self.calls.append(SimpleNamespace(contents=contents, config=config))
        schema = config.response_schema
        if schema is gemini.InvigilatorVerdict:
            return SimpleNamespace(text=json.dumps(self.invigilator))
        if schema is gemini.GroupTurn:
            payload = self.opening if contents == "Write the messages now." else self.group
            return SimpleNamespace(text=json.dumps({"messages": payload}))
        return SimpleNamespace(text="Hi! Can you explain CVD?")

    def of(self, schema):
        return [c for c in self.calls if c.config.response_schema is schema]


class GroupChatTests(RouteBase):
    def setUp(self):
        super().setUp()
        self.models = FakeModels(
            SO_SO,
            group=[
                {"agent": "a3", "content": "Priya: Is there an exact temperature?"},
                {"agent": "a2", "content": "But why does it need heat at all?"},
            ],
            opening=[
                {"agent": "a1", "content": "Hi! Can you explain CVD to us?"},
                {"agent": "a2", "content": "Hi, I'm Sam. I'll be the one asking 'but why?'"},
                {"agent": "a3", "content": "Priya here. I like exact formulas."},
            ],
        )
        p = patch("gemini._client", return_value=SimpleNamespace(models=self.models))
        p.start()
        self.addCleanup(p.stop)

    def test_three_classmates(self):
        self.save({"agents": 3, "creativity": 0.9})
        session = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        # The question, then a hello from each of the others, all in one call.
        self.assertEqual([(m["agent"], m["name"], "opening" in m) for m in session["transcript"]],
                         [("a1", "Mentora", True), ("a2", "Sam", False), ("a3", "Priya", False)])
        self.assertEqual(len(self.models.calls), 1)
        self.assertEqual(self.models.calls[0].config.temperature, 0.9)

        res = self.post("/api/protege/turn", {"session_id": session["session_id"], "explanation": "Gases react."})
        self.assertEqual(res.status_code, 200, res.json)
        body = res.json
        # The second topic answer's lead is a2 (answers 1 % 3), and goes first.
        self.assertEqual(body["replies"], [
            {"agent": "a2", "name": "Sam", "content": "But why does it need heat at all?"},
            {"agent": "a3", "name": "Priya", "content": "Is there an exact temperature?"},
        ])
        self.assertEqual(body["reply"], "But why does it need heat at all?")
        self.assertEqual(body["session"]["transcript"][-2:], [
            {"role": "assistant", "content": "But why does it need heat at all?", "agent": "a2", "name": "Sam"},
            {"role": "assistant", "content": "Is there an exact temperature?", "agent": "a3", "name": "Priya"},
        ])
        [marked] = self.models.of(gemini.InvigilatorVerdict)
        self.assertEqual(marked.config.temperature, 0.1)
        [group] = [c for c in self.models.of(gemini.GroupTurn) if c.contents != "Write the messages now."]
        self.assertEqual(group.config.temperature, 0.9)
        self.assertIn("- a2 Sam (LEAD)", group.config.system_instruction)
        self.assertIn("AI STUDENT Sam (learning): Hi, I'm Sam.", group.contents)
        self.assertEqual(group.config.max_output_tokens, 64 + 3 * 320)

        # The header shows who is in the chat.
        chat = self.client.get("/api/protege/chat?module_id=m1", headers=self.headers).json
        self.assertEqual(chat["agents"], [{"id": "a1", "name": "Mentora", "personality": "curious"},
                                          {"id": "a2", "name": "Sam", "personality": "sceptic"},
                                          {"id": "a3", "name": "Priya", "personality": "precise"}])
        self.assertEqual(chat["settings"]["agents"], 3)

    def test_settings_never_reach_the_marking(self):
        self.save({"agents": 2, "creativity": 0.2, "classmates": [{"id": "a1", "challenge": 1, "personality": "beginner"}]})
        session = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        self.post("/api/protege/turn", {"session_id": session["session_id"], "explanation": "Gases react."})
        [marked] = self.models.of(gemini.InvigilatorVerdict)
        self.assertEqual(marked.config.temperature, 0.1)
        self.assertNotIn("beginner", str(marked.contents).lower())
        self.assertEqual(marked.contents[0], gemini.INVIGILATOR_PROMPT)

    def test_no_settings_row_is_todays_chat(self):
        session = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        [opening] = self.models.calls
        self.assertIsNone(opening.config.response_schema)  # one classmate: a plain question, no hellos
        self.assertEqual(opening.config.temperature, 0.7)
        self.assertIn("15 to 50 words", opening.config.system_instruction)
        self.assertEqual([(m["agent"], m["name"]) for m in session["transcript"]], [("a1", "Mentora")])

        self.models.group = [{"agent": "a1", "content": "Why does it need heat?"}]
        body = self.post("/api/protege/turn", {"session_id": session["session_id"], "explanation": "Gases."}).json
        self.assertEqual(set(body), {"reply", "replies", "assessment", "session", "finished"})
        self.assertEqual(body["reply"], "Why does it need heat?")
        self.assertEqual(body["replies"], [{"agent": "a1", "name": "Mentora", "content": "Why does it need heat?"}])
        self.assertEqual(body["session"]["transcript"][-1]["agent"], "a1")

    def test_a_renamed_classmate_keeps_their_old_name_in_history(self):
        self.save({"agents": 2})
        session = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        self.save({"agents": 2, "classmates": [{"id": "a2", "name": "Sid"}]})
        self.models.group = [{"agent": "a1", "content": "Why?"}, {"agent": "a2", "content": "Yeah, why?"}]
        body = self.post("/api/protege/turn", {"session_id": session["session_id"], "explanation": "Gases."}).json
        names = [(m.get("agent"), m.get("name")) for m in body["session"]["transcript"] if m["role"] == "assistant"]
        self.assertEqual(names, [("a1", "Mentora"), ("a2", "Sam"), ("a2", "Sid"), ("a1", "Mentora")])


class LeadRotationTests(RouteBase):
    def setUp(self):
        super().setUp()
        self.invigilate = patch("gemini.protege_invigilate", return_value=SO_SO).start()
        self.group = patch("gemini.protege_group_turn", side_effect=lambda own, topic, cs, lead, *a: [
            {"agent": lead, "name": next(c["name"] for c in cs if c["id"] == lead), "content": "Why?"}]).start()
        self.opening = patch("gemini.protege_open_question", side_effect=self.open).start()
        self.addCleanup(patch.stopall)

    @staticmethod
    def open(topic, week, context, previous, lead, others, creativity):
        return [{"agent": c["id"], "name": c["name"], "content": "Hi"} for c in [lead, *others]] if others else "Q?"

    def test_across_turns_and_topics(self):
        self.save({"agents": 3, "turns_per_topic": 4})
        session = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]
        self.assertEqual(self.opening.call_args.args[4]["id"], "a1")
        self.assertEqual([c["id"] for c in self.opening.call_args.args[5]], ["a2", "a3"])
        leads = []
        for i in range(4):
            body = self.post("/api/protege/turn", {"session_id": session["session_id"], "explanation": f"Try {i}"}).json
            if not body["finished"]:
                leads.append(self.group.call_args.args[3])
        self.assertEqual(leads, ["a2", "a3", "a1"])
        # turns_per_topic from the settings closed it after 4 answers.
        self.assertTrue(body["finished"])
        self.assertEqual((body["reply"], body["replies"]), (None, []))
        # The second topic of the chat is opened by the second classmate, with no hellos.
        self.assertEqual(self.opening.call_args.args[4]["id"], "a2")
        self.assertEqual(self.opening.call_args.args[5], [])
        self.assertEqual(body["next"]["transcript"][0]["agent"], "a2")
        self.assertEqual(self.group.call_args.args[4], 0.7)

    def test_lead_of(self):
        group = classmates(3)
        self.assertEqual([lead_of(group, n)["id"] for n in range(5)], ["a1", "a2", "a3", "a1", "a2"])


class MembersTests(RouteBase):
    """Classmates joining and leaving a live chat (POST /api/protege/chat/members)."""

    GOOD = {"understanding": 0.9, "accurate": True, "inaccuracies": [], "gaps": [], "complete": True,
            "feedback": "Clear."}

    def setUp(self):
        super().setUp()
        self.invigilate = patch("gemini.protege_invigilate", return_value=SO_SO).start()
        self.group = patch("gemini.protege_group_turn", side_effect=lambda own, topic, cs, lead, *a: [
            {"agent": lead, "name": next(c["name"] for c in cs if c["id"] == lead), "content": "Why?"}]).start()
        self.opening = patch("gemini.protege_open_question", side_effect=LeadRotationTests.open).start()
        self.lines = patch("gemini.protege_member_lines", return_value={"a2": "Hi, I'm Sam! I'm all about 'but why'."}).start()
        self.addCleanup(patch.stopall)

    def members(self):
        return self.post("/api/protege/chat/members", {"module_id": "m1"})

    def row(self, session_id):
        return next(r for r in self.db["protege_sessions"] if r["session_id"] == session_id)

    def events(self, session_id):
        return [(m["event"], m["agent"], m["name"], m["content"])
                for m in self.row(session_id)["transcript"] if m.get("event")]

    def test_joining_then_leaving(self):
        self.save({"agents": 1})
        sid = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]["session_id"]
        self.assertEqual(self.row(sid)["transcript"][0]["opening"]["members"], ["a1"])

        self.save({"agents": 3})
        res = self.members()
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual((res.json["joined"], res.json["left"]), (["a2", "a3"], []))
        # a3 got no line from the AI, so the catalogue's intro stands in.
        self.assertEqual(self.events(sid), [
            ("join", "a2", "Sam", "Hi, I'm Sam! I'm all about 'but why'."),
            ("join", "a3", "Priya", "Hi, I'm Priya! I like things exact, so I'll ask for definitions and formulas."),
        ])
        self.assertEqual(res.json["session"]["transcript"][-1]["event"], "join")
        self.assertEqual(self.row(sid)["transcript"][0]["opening"]["members"], ["a1", "a2", "a3"])
        self.assertEqual([c["id"] for c in self.lines.call_args.args[0]], ["a2", "a3"])

        # Calling again changes nothing: no second join, no AI call.
        again = self.members().json
        self.assertEqual((again["joined"], again["left"]), ([], []))
        self.assertEqual(len(self.events(sid)), 2)
        self.assertEqual(self.lines.call_count, 1)

        self.save({"agents": 2})
        res = self.members().json
        self.assertEqual((res["joined"], res["left"]), ([], ["a3"]))
        self.assertEqual(self.events(sid)[-1], ("leave", "a3", "Priya", protege.catalogue.LEAVE_FALLBACK))
        self.assertEqual(self.row(sid)["transcript"][0]["opening"]["members"], ["a1", "a2"])

    def test_the_ai_failing_does_not_fail_the_route(self):
        self.save({"agents": 1})
        sid = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]["session_id"]
        self.save({"agents": 2})
        self.lines.side_effect = gemini.GeminiError("busy", 429)
        res = self.members()
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual(self.events(sid), [("join", "a2", "Sam", "Hi, I'm Sam! Fair warning: I'll keep asking why "
                                                                  "until I'm convinced.")])

    def test_a_new_group_chat_already_has_its_members(self):
        self.save({"agents": 3})
        self.post("/api/protege/chat/next", {"module_id": "m1"})
        self.assertEqual(self.members().json["joined"], [])  # the hellos were their joins
        self.lines.assert_not_called()

    def test_no_live_chat_and_someone_elses_module(self):
        self.assertEqual(self.members().status_code, 409)
        with patch("ingest.user_module", return_value=None):
            self.assertEqual(self.members().status_code, 404)
        self.assertEqual(self.post("/api/protege/chat/members", {}).status_code, 400)

    def test_members_live_on_the_chats_first_topic(self):
        self.save({"agents": 1, "turns_per_topic": 2})
        first = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]["session_id"]
        for text in ("One.", "Two."):
            body = self.post("/api/protege/turn", {"session_id": first, "explanation": text}).json
        second = body["next"]["session_id"]
        self.save({"agents": 2, "turns_per_topic": 2})
        self.members()
        self.assertEqual(self.row(first)["transcript"][0]["opening"]["members"], ["a1", "a2"])
        self.assertEqual([e[0] for e in self.events(second)], ["join"])
        self.assertEqual(self.events(first), [])

    def test_joins_are_not_teaching(self):
        self.save({"agents": 1, "turns_per_topic": 2})
        sid = self.post("/api/protege/chat/next", {"module_id": "m1"}).json["session"]["session_id"]
        self.save({"agents": 3, "turns_per_topic": 2})
        self.members()
        body = self.post("/api/protege/turn", {"session_id": sid, "explanation": "Gases react."}).json
        self.assertFalse(body["finished"])  # two join lines did not count as answers
        marked = self.invigilate.call_args.args[0]
        self.assertFalse(any(m.get("event") for m in marked))
        # Lead rotation counts answers only: one answer, so a2 leads.
        self.assertEqual(self.group.call_args.args[3], "a2")
        # The classmates themselves see who joined.
        self.assertEqual(sum(1 for m in self.group.call_args.args[0] if m.get("event") == "join"), 2)
        body = self.post("/api/protege/turn", {"session_id": sid, "explanation": "Heat drives it."}).json
        self.assertTrue(body["finished"])

    def test_own_turns_skips_events(self):
        t = [{"role": "assistant", "content": "Q"}, {"role": "assistant", "content": "Hi", "event": "join"},
             {"role": "user", "content": "A"}]
        self.assertEqual([m["content"] for m in protege.own_turns(t, None)], ["Q", "A"])
        self.assertEqual(protege.own_turns(t, None, events=True), t)


class MemberLinesTests(unittest.TestCase):
    def test_only_good_lines_are_kept(self):
        replies = [
            {"agent": "a2", "content": "Sam: Hi, I'm Sam! I'll keep asking why."},
            {"agent": "a3", "content": "Hi, I'm Priya! Shall we start?"},  # a question: fallback instead
            {"agent": "a9", "content": "Who?"},
            {"agent": "a1", "content": " ".join(["word"] * 31)},  # too long
        ]
        models = FakeModels(None, None, None)
        models.generate_content = lambda model, contents, config: (
            models.calls.append(config) or SimpleNamespace(text=json.dumps({"messages": replies})))
        group = classmates(3)
        with patch("gemini._client", return_value=SimpleNamespace(models=models)):
            lines = gemini.protege_member_lines(group[1:], group[:1], "CVD", 0.4)
        self.assertEqual(lines, {"a2": "Hi, I'm Sam! I'll keep asking why."})
        [config] = models.calls
        self.assertEqual(config.temperature, 0.4)
        self.assertIn("JOINING:\n- a2 Sam:", config.system_instruction)
        self.assertIn("LEAVING:\n- a1 Mentora:", config.system_instruction)
        self.assertIn("Messages 8-25 words.", config.system_instruction)
        self.assertEqual(gemini.protege_member_lines([], []), {})

    def test_marking_and_recaps_skip_events(self):
        messages = [{"role": "user", "content": "Gases."},
                    {"role": "assistant", "content": "Hi, I'm Sam!", "agent": "a2", "name": "Sam", "event": "join"}]
        self.assertNotIn("Hi, I'm Sam", gemini._transcript(gemini._teaching(messages)))
        self.assertIn("AI STUDENT Sam (just joined the chat): Hi, I'm Sam!", gemini._transcript(messages))


class RecapTests(unittest.TestCase):
    def test_a_group_recap_speaks_for_everyone(self):
        models = FakeModels(None, None, None)
        recap = {"intro": "Here's what we learned!", "topics": [], "revisit": []}
        models.generate_content = lambda model, contents, config: (
            models.calls.append(contents) or SimpleNamespace(text=json.dumps(recap)))
        with patch("gemini._client", return_value=SimpleNamespace(models=models)):
            gemini.protege_chat_summary([], "", classmates(1))
            gemini.protege_chat_summary([], "", classmates(3))
        self.assertEqual(models.calls[0][0], gemini.RECAP_PROMPT)
        self.assertIn("speaks for all of them", models.calls[1][0])
        self.assertIn("in the voice of Mentora", models.calls[1][0])


if __name__ == "__main__":
    unittest.main()
