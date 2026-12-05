"""Focus sessions: the arithmetic (focus.py) and the routes (routes/focus.py),
with a fake Supabase and the clock pinned."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from flask import Flask

import auth
import focus
from routes import calendar
from routes import focus as routes
from tests.fakes import FakeSupabase

USER = "auth0|u1"
MODULE = "33333333-3333-4333-8333-333333333333"
NOW = datetime(2026, 10, 27, 6, 0, tzinfo=timezone.utc)  # 2pm in Singapore
SGT = 480


def session(minutes=25, status="completed", started=NOW - timedelta(hours=1), focused=None, **extra):
    row = {
        "session_id": extra.pop("session_id", "s1"),
        "user_id": USER,
        "module_id": None,
        "planned_minutes": minutes,
        "status": status,
        "started_at": started.isoformat(),
        "resumed_at": None,
        "focused_seconds": minutes * 60 if focused is None else focused,
        "ended_at": (started + timedelta(minutes=minutes)).isoformat() if status in ("completed", "abandoned") else None,
    }
    row.update(extra)
    return row


class Arithmetic(unittest.TestCase):
    def test_running_time_is_capped_at_the_plan(self):
        row = session(status="running", focused=120, resumed_at=(NOW - timedelta(minutes=5)).isoformat())
        self.assertEqual(focus.focused_seconds(row, NOW), 120 + 300)
        self.assertEqual(focus.focused_seconds(row, NOW + timedelta(hours=5)), 25 * 60)
        self.assertIsNone(focus.finished_at(row, NOW))
        self.assertEqual(focus.finished_at(row, NOW + timedelta(hours=1)), NOW + timedelta(minutes=18))

    def test_levels(self):
        self.assertEqual([focus.level_floor(n) for n in (1, 2, 3, 4, 5)], [0, 60, 180, 360, 600])
        self.assertEqual(focus.level_for(0)["level"], 1)
        self.assertEqual(focus.level_for(59)["level"], 1)
        self.assertEqual(focus.level_for(60)["level"], 2)
        self.assertEqual(focus.level_for(400), {"level": 4, "xp": 400, "level_xp": 360, "next_level_xp": 600})

    def test_stats(self):
        rows = [
            session(minutes=50, module_id=MODULE),
            session(minutes=25, status="abandoned", focused=600, started=NOW - timedelta(minutes=30), session_id="s2"),
            session(minutes=25, started=NOW - timedelta(days=9), session_id="s3"),
        ]
        out = focus.stats(rows, NOW, SGT, {MODULE: "SC2001"})
        self.assertEqual((out["today_minutes"], out["total_minutes"], out["completed_today"]), (60, 85, 1))
        self.assertEqual(out["days"][-1], {"date": "2026-10-27", "minutes": 60})
        self.assertEqual(len(out["days"]), 14)
        self.assertEqual(out["modules"][0], {"module_id": MODULE, "module_code": "SC2001", "minutes": 50})
        # XP from finished blocks only, less 10 for the give-up, which came
        # after the last finish.
        self.assertEqual(out["mascot"]["xp"], 65)
        self.assertTrue(out["mascot"]["sleepy"])
        # Coins: 50 min is 10 + 2, 25 min is 5 + 2; the give-up earns none.
        self.assertEqual(out["coins"], {"earned": 19, "spent": 0, "balance": 19})
        self.assertEqual(focus.stats(rows, NOW, SGT, {}, coins_spent=15)["coins"]["balance"], 4)

    def test_xp_never_goes_below_zero(self):
        rows = [session(status="abandoned", focused=600)]
        self.assertEqual(focus.stats(rows, NOW, SGT, {})["mascot"]["xp"], 0)

    def test_finishing_a_block_wakes_the_mascot(self):
        rows = [
            session(status="abandoned", focused=600, started=NOW - timedelta(hours=3)),
            session(started=NOW - timedelta(hours=1), session_id="s2"),
        ]
        self.assertFalse(focus.stats(rows, NOW, SGT, {})["mascot"]["sleepy"])

    def test_yesterdays_give_up_does_not_count(self):
        rows = [session(status="abandoned", focused=600, started=NOW - timedelta(days=1))]
        self.assertFalse(focus.stats(rows, NOW, SGT, {})["mascot"]["sleepy"])


class Routes(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(routes.bp)
        self.client = app.test_client()
        self.db = FakeSupabase(
            workspaces=[{"workspace_id": "w1", "user_id": USER}],
            modules=[{"module_id": MODULE, "workspace_id": "w1", "module_code": "SC2001"}],
            focus_sessions=[],
        )
        self.now = NOW
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", return_value={"sub": USER, "email_verified": True}),
            mock.patch.object(routes, "get_supabase_admin", return_value=self.db),
            mock.patch.object(calendar, "get_supabase_admin", return_value=self.db),
            mock.patch.object(routes, "_now", side_effect=lambda: self.now),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, path, **body):
        return self.client.post(f"/api/focus{path}?tz_offset_minutes={SGT}", json=body)

    def rows(self):
        return self.db.rows["focus_sessions"]

    def test_a_full_block(self):
        response = self.post("/start", minutes=25, module_id=MODULE)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        sid = response.get_json()["session"]["session_id"]
        self.assertEqual(response.get_json()["session"]["remaining_seconds"], 1500)

        self.now += timedelta(minutes=10)
        paused = self.post(f"/{sid}/pause").get_json()["session"]
        self.assertEqual((paused["status"], paused["focused_seconds"]), ("paused", 600))

        self.now += timedelta(hours=2)  # paused time does not count
        resumed = self.post(f"/{sid}/resume").get_json()["session"]
        self.assertEqual(resumed["remaining_seconds"], 900)

        self.now += timedelta(minutes=5)
        self.assertEqual(self.post(f"/{sid}/finish").status_code, 409)  # 10 minutes still to go

        self.now += timedelta(minutes=10)
        done = self.post(f"/{sid}/finish").get_json()
        self.assertIsNone(done["session"])
        self.assertEqual(self.rows()[0]["status"], "completed")
        self.assertEqual(done["stats"]["mascot"]["xp"], 25)
        self.assertEqual(done["stats"]["today_minutes"], 25)

    def test_a_block_that_ran_out_with_the_tab_shut_is_finished_on_the_next_read(self):
        sid = self.post("/start", minutes=30).get_json()["session"]["session_id"]
        self.now += timedelta(hours=3)
        body = self.client.get(f"/api/focus?tz_offset_minutes={SGT}").get_json()
        self.assertIsNone(body["session"])
        self.assertEqual(body["stats"]["mascot"]["xp"], 30)
        # The browser's finish arrives late: still fine.
        self.assertEqual(self.post(f"/{sid}/finish").status_code, 200)

    def test_one_block_at_a_time(self):
        self.post("/start", minutes=25)
        again = self.post("/start", minutes=50)
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.get_json()["session"]["planned_minutes"], 25)

    def test_giving_up(self):
        sid = self.post("/start", minutes=25).get_json()["session"]["session_id"]
        self.now += timedelta(minutes=12)
        body = self.post(f"/{sid}/give-up").get_json()
        self.assertEqual(self.rows()[0]["status"], "abandoned")
        self.assertEqual(body["stats"]["today_minutes"], 12)
        self.assertTrue(body["stats"]["mascot"]["sleepy"])

    def test_a_misclick_leaves_nothing(self):
        sid = self.post("/start", minutes=25).get_json()["session"]["session_id"]
        self.now += timedelta(seconds=20)
        body = self.post(f"/{sid}/give-up").get_json()
        self.assertEqual(self.rows(), [])
        self.assertFalse(body["stats"]["mascot"]["sleepy"])

    def test_bad_input(self):
        self.assertEqual(self.post("/start", minutes=0).status_code, 400)
        self.assertEqual(self.post("/start", minutes=25, module_id="44444444-4444-4444-8444-444444444444").status_code, 400)
        self.assertEqual(self.post("/nope/pause").status_code, 404)


if __name__ == "__main__":
    unittest.main()
