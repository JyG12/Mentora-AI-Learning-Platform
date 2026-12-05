"""Friends: name#tags (friends.py) and the routes (routes/friends.py), with a
fake Supabase, the clock pinned, and the signed-in student switchable."""

import random
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from flask import Flask

import auth
import friends
from routes import friends as routes
from tests.fakes import FakeSupabase

ME, ALEX, SAM = "auth0|me", "auth0|alex", "auth0|sam"
NOW = datetime(2026, 10, 28, 6, 0, tzinfo=timezone.utc)  # 2pm in Singapore
SGT = 480


def user(user_id, name, email, handle=None, tag=None):
    return {
        "user_id": user_id,
        "user_email": email,
        "full_name": name,
        "handle": handle,
        "handle_tag": tag,
        "mascot": None,
        "avatar_url": None,
    }


def block(user_id, minutes, status="completed", started=NOW - timedelta(hours=1), **extra):
    return {
        "session_id": f"{user_id}-{minutes}-{status}",
        "user_id": user_id,
        "module_id": None,
        "planned_minutes": minutes,
        "status": status,
        "started_at": started.isoformat(),
        "resumed_at": extra.get("resumed_at"),
        "focused_seconds": extra.get("focused", minutes * 60),
        "ended_at": None if status == "running" else (started + timedelta(minutes=minutes)).isoformat(),
    }


class NameTags(unittest.TestCase):
    def test_parsing(self):
        self.assertEqual(friends.parse_name_tag("jayce#4821"), ("jayce", "4821"))
        self.assertEqual(friends.parse_name_tag(" @Jayce # 0042 "), ("Jayce", "0042"))
        for bad in ("jayce", "jayce#48", "j#4821", "jay ce#4821", "", None):
            self.assertIsNone(friends.parse_name_tag(bad), bad)

    def test_default_handle(self):
        self.assertEqual(friends.default_handle("Jayce Tan", "x@y.com"), "Jayce")
        self.assertEqual(friends.default_handle("李", "jt.2026@e.ntu.edu.sg"), "jt2026")
        self.assertEqual(friends.default_handle(None, None), "student")

    def test_pick_tag(self):
        self.assertEqual(friends.pick_tag({"1111"}, keep="2222"), "2222")
        self.assertNotEqual(friends.pick_tag({"2222"}, keep="2222", rng=random.Random(1)), "2222")
        self.assertIsNone(friends.pick_tag({f"{n:04d}" for n in range(10000)}))

    def test_check_handle(self):
        self.assertEqual(friends.check_handle(" jay_ce "), "jay_ce")
        with self.assertRaises(friends.InvalidHandle):
            friends.check_handle("jay ce")


class Routes(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(routes.bp)
        self.client = app.test_client()
        self.db = FakeSupabase(
            users=[
                user(ME, "Jayce Tan", "jayce@e.ntu.edu.sg"),
                user(ALEX, "Alex Lim", "alex@e.ntu.edu.sg", "alex", "1234"),
                user(SAM, "Sam", "sam@e.ntu.edu.sg", "Jayce", "0001"),
            ],
            friendships=[],
            focus_sessions=[],
        )
        self.as_user = ME
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(
                auth, "_verify_id_token", side_effect=lambda _t: {"sub": self.as_user, "email_verified": True}
            ),
            mock.patch.object(routes, "get_supabase_admin", return_value=self.db),
            mock.patch.object(routes, "_now", return_value=NOW),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, method, path="", **body):
        url = f"/api/friends{path}?tz_offset_minutes={SGT}"
        return getattr(self.client, method)(url, json=body) if body else getattr(self.client, method)(url)

    def users(self):
        return {u["user_id"]: u for u in self.db.rows["users"]}

    def test_a_name_tag_is_given_on_first_visit_and_never_clashes(self):
        me = self.call("get").get_json()["me"]
        self.assertEqual(me["handle"], "Jayce")
        # Sam is already Jayce#0001, and case does not make a different name.
        self.assertNotEqual(me["tag"], "0001")
        self.assertRegex(me["tag"], r"^\d{4}$")
        self.assertEqual(self.call("get").get_json()["me"]["tag"], me["tag"])  # kept

    def test_renaming_keeps_the_tag_when_it_is_free(self):
        tag = self.call("get").get_json()["me"]["tag"]
        renamed = self.call("patch", "/me", handle="jt_studies")
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual((renamed.get_json()["me"]["handle"], renamed.get_json()["me"]["tag"]), ("jt_studies", tag))
        self.assertEqual(self.call("patch", "/me", handle="no spaces").status_code, 400)

    def test_renaming_onto_a_taken_name_tag_picks_another_tag(self):
        self.users()[ME].update(handle="Jayce", handle_tag="1234")
        body = self.call("patch", "/me", handle="ALEX").get_json()
        self.assertEqual(body["me"]["handle"], "ALEX")
        self.assertNotEqual(body["me"]["tag"], "1234")  # alex#1234 is Alex's

    def test_request_accept_and_see_each_others_time(self):
        self.db.rows["focus_sessions"] = [
            block(ALEX, 50),
            block(ALEX, 25, status="running", started=NOW - timedelta(minutes=5), resumed_at=(NOW - timedelta(minutes=5)).isoformat(), focused=0),
            block(ALEX, 30, started=NOW - timedelta(days=3)),
        ]
        sent = self.call("post", "/requests", name_tag="Alex#1234")
        self.assertEqual(sent.status_code, 201, sent.get_data(as_text=True))
        self.assertEqual(sent.get_json()["outgoing"][0]["handle"], "alex")
        self.assertNotIn("today_minutes", sent.get_json()["outgoing"][0])  # no stats before accepting

        self.as_user = ALEX
        incoming = self.call("get").get_json()["incoming"]
        self.assertEqual(incoming[0]["name"], "Jayce Tan")
        accepted = self.call("post", f"/{incoming[0]['friendship_id']}/accept").get_json()
        self.assertEqual([f["name"] for f in accepted["friends"]], ["Jayce Tan"])

        self.as_user = ME
        friend = self.call("get").get_json()["friends"][0]
        self.assertEqual(friend["name"], "Alex Lim")
        self.assertEqual((friend["today_minutes"], friend["total_minutes"]), (55, 85))
        self.assertTrue(friend["focusing"])
        self.assertEqual(friend["level"], 2)  # 80 XP from finished blocks

    def test_asking_someone_who_already_asked_you_is_a_yes(self):
        self.db.rows["friendships"] = [
            {"friendship_id": "f1", "requester_id": ALEX, "addressee_id": ME, "status": "pending", "created_at": NOW.isoformat(), "responded_at": None}
        ]
        body = self.call("post", "/requests", name_tag="alex#1234").get_json()
        self.assertEqual(len(body["friends"]), 1)
        self.assertEqual(body["incoming"], [])

    def test_requests_that_cannot_be_sent(self):
        me = self.call("get").get_json()["me"]
        self.assertEqual(self.call("post", "/requests", name_tag="alex").status_code, 400)
        self.assertEqual(self.call("post", "/requests", name_tag="alex#9999").status_code, 404)
        self.assertEqual(self.call("post", "/requests", name_tag=f"jayce#{me['tag']}").status_code, 400)
        self.call("post", "/requests", name_tag="alex#1234")
        self.assertEqual(self.call("post", "/requests", name_tag="alex#1234").status_code, 409)

    def test_only_the_two_of_them_can_touch_a_friendship(self):
        self.call("post", "/requests", name_tag="alex#1234")
        fid = self.db.rows["friendships"][0]["friendship_id"]
        self.assertEqual(self.call("post", f"/{fid}/accept").status_code, 404)  # the sender cannot accept
        self.as_user = SAM
        self.assertEqual(self.call("delete", f"/{fid}").status_code, 404)
        self.assertEqual(len(self.db.rows["friendships"]), 1)
        self.as_user = ALEX
        self.assertEqual(self.call("delete", f"/{fid}").get_json()["incoming"], [])  # declined
        self.assertEqual(self.db.rows["friendships"], [])


if __name__ == "__main__":
    unittest.main()
