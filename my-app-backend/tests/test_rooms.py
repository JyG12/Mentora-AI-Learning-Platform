"""Study rooms (routes/rooms.py), with a fake Supabase, the clock movable,
and the signed-in student switchable."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from flask import Flask

import auth
from routes import friends as friend_routes
from routes import rooms as routes
from tests.fakes import FakeSupabase

ME, ALEX, SAM, ZOE = "auth0|me", "auth0|alex", "auth0|sam", "auth0|zoe"
ROOM = "11111111-1111-4111-8111-111111111111"
NOW = datetime(2026, 10, 28, 6, 0, tzinfo=timezone.utc)
SGT = 480


def user(user_id, name, handle):
    return {"user_id": user_id, "full_name": name, "handle": handle, "handle_tag": "0001", "mascot": None}


def friendship(a, b, status="accepted"):
    return {
        "friendship_id": f"{a}-{b}",
        "requester_id": a,
        "addressee_id": b,
        "status": status,
        "created_at": NOW.isoformat(),
        "responded_at": NOW.isoformat(),
    }


class Rooms(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(routes.bp)
        self.client = app.test_client()
        # Alex is friends with me and with Sam; Sam and I are not friends; Zoe knows no one.
        self.db = FakeSupabase(
            users=[user(ME, "Jayce Tan", "jayce"), user(ALEX, "Alex Lim", "alex"), user(SAM, "Sam", "sam"), user(ZOE, "Zoe", "zoe")],
            friendships=[friendship(ME, ALEX), friendship(SAM, ALEX), friendship(ZOE, ME, "pending")],
            study_rooms=[],
            study_room_members=[],
            focus_sessions=[],
        )
        self.as_user, self.now = ME, NOW
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", side_effect=lambda _t: {"sub": self.as_user, "email_verified": True}),
            mock.patch.object(routes, "get_supabase_admin", return_value=self.db),
            mock.patch.object(friend_routes, "get_supabase_admin", return_value=self.db),
            mock.patch.object(routes, "_now", side_effect=lambda: self.now),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, method, path="", **body):
        url = f"/api/rooms{path}?tz_offset_minutes={SGT}"
        return getattr(self.client, method)(url, json=body)

    def alex_opens_a_room(self):
        self.db.rows["study_rooms"].append({"room_id": ROOM, "owner_id": ALEX, "name": "Library", "created_at": NOW.isoformat()})
        self.db.rows["study_room_members"].append(
            {"user_id": ALEX, "room_id": ROOM, "joined_at": NOW.isoformat(), "last_seen_at": NOW.isoformat()}
        )

    def test_opening_a_room_names_it_after_you(self):
        body = self.call("post").get_json()
        self.assertEqual(body["room"]["name"], "Jayce's room")
        self.assertTrue(body["room"]["is_owner"])
        self.assertEqual([m["is_me"] for m in body["room"]["members"]], [True])
        self.assertEqual(self.call("post", name="  Exam   cram ").get_json()["room"]["name"], "Exam cram")
        self.assertEqual(len(self.db.rows["study_rooms"]), 1)  # the first room closed when I left it

    def test_friends_see_and_join_and_see_each_others_timers(self):
        self.alex_opens_a_room()
        self.db.rows["focus_sessions"] = [
            {
                "session_id": "s1",
                "user_id": ALEX,
                "module_id": None,
                "planned_minutes": 25,
                "status": "running",
                "started_at": (NOW - timedelta(minutes=10)).isoformat(),
                "resumed_at": (NOW - timedelta(minutes=10)).isoformat(),
                "focused_seconds": 0,
                "ended_at": None,
            }
        ]
        listed = self.call("get").get_json()
        self.assertIsNone(listed["room"])
        self.assertEqual([r["name"] for r in listed["open"]], ["Library"])
        self.assertTrue(listed["open"][0]["members"][0]["focusing"])

        inside = self.call("post", f"/{ROOM}/join").get_json()["room"]
        alex = next(m for m in inside["members"] if not m["is_me"])
        self.assertEqual(alex["timer"]["status"], "running")
        self.assertEqual(alex["timer"]["remaining_seconds"], 15 * 60)
        me = next(m for m in inside["members"] if m["is_me"])
        self.assertEqual(me["timer"]["status"], "idle")

    def test_only_the_owners_friends_can_get_in(self):
        self.alex_opens_a_room()
        for outsider in (ZOE,):
            self.as_user = outsider
            self.assertEqual(self.call("get").get_json()["open"], [])
            self.assertEqual(self.call("post", f"/{ROOM}/join").status_code, 404)
        self.assertEqual(self.call("post", "/not-a-uuid/join").status_code, 404)

    def test_the_owner_leaving_hands_the_room_on_and_the_last_one_out_closes_it(self):
        self.alex_opens_a_room()
        self.call("post", f"/{ROOM}/join")
        self.as_user = ALEX
        self.assertIsNone(self.call("post", "/leave").get_json()["room"])
        self.assertEqual(self.db.rows["study_rooms"][0]["owner_id"], ME)
        self.as_user = ME
        self.assertTrue(self.call("get").get_json()["room"]["is_owner"])
        self.call("post", "/leave")
        self.assertEqual(self.db.rows["study_rooms"], [])

    def test_someone_who_shut_the_tab_drops_out(self):
        self.alex_opens_a_room()
        self.call("post", f"/{ROOM}/join")
        self.now += timedelta(minutes=5)  # Alex's page stopped polling; mine keeps going
        room = self.call("get").get_json()["room"]
        self.assertEqual([m["is_me"] for m in room["members"]], [True])
        self.assertTrue(room["is_owner"])

    def test_a_full_room(self):
        self.alex_opens_a_room()
        for n in range(routes.MAX_MEMBERS - 1):
            self.db.rows["study_room_members"].append(
                {"user_id": f"auth0|x{n}", "room_id": ROOM, "joined_at": NOW.isoformat(), "last_seen_at": NOW.isoformat()}
            )
        self.assertEqual(self.call("post", f"/{ROOM}/join").status_code, 409)


if __name__ == "__main__":
    unittest.main()
