"""The mascot shop (shop.py, routes/shop.py), with a fake Supabase and the clock pinned."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from flask import Flask

import auth
import shop
from routes import focus as focus_routes
from routes import shop as routes
from tests.fakes import FakeSupabase

USER = "auth0|u1"
NOW = datetime(2026, 10, 28, 6, 0, tzinfo=timezone.utc)


def finished(minutes, n):
    start = NOW - timedelta(hours=n + 1)
    return {
        "session_id": f"s{n}",
        "user_id": USER,
        "module_id": None,
        "planned_minutes": minutes,
        "status": "completed",
        "started_at": start.isoformat(),
        "resumed_at": None,
        "focused_seconds": minutes * 60,
        "ended_at": (start + timedelta(minutes=minutes)).isoformat(),
    }


class Gear(unittest.TestCase):
    def test_clean_gear(self):
        self.assertEqual(shop.clean_gear({"hat": "cap", "neck": "cap", "held": "nope", "x": "book"}), {"hat": "cap"})
        self.assertEqual(shop.clean_gear({"hat": "cap"}, owned=set()), {})
        self.assertEqual(shop.clean_gear(None), {})

    def test_every_item_has_a_known_slot_and_a_unique_id(self):
        self.assertTrue(all(i["slot"] in shop.SLOTS for i in shop.ITEMS))
        self.assertEqual(len(shop.BY_ID), len(shop.ITEMS))


class Routes(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(routes.bp)
        self.client = app.test_client()
        # Three 50-minute blocks: 150 XP (level 2) and 3 * (10 + 2) = 36 coins.
        self.db = FakeSupabase(
            users=[{"user_id": USER, "mascot_gear": {}}],
            workspaces=[],
            focus_sessions=[finished(50, 1), finished(50, 2), finished(50, 3)],
            shop_purchases=[],
        )
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", return_value={"sub": USER, "email_verified": True}),
            mock.patch.object(routes, "get_supabase_admin", return_value=self.db),
            mock.patch.object(focus_routes, "get_supabase_admin", return_value=self.db),
            mock.patch.object(focus_routes, "_now", return_value=NOW),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, path, **body):
        return self.client.post(f"/api/shop{path}", json=body)

    def test_buying_spends_coins_and_puts_it_on(self):
        body = self.client.get("/api/shop").get_json()
        self.assertEqual((body["coins"]["balance"], body["level"]), (36, 2))
        bought = self.post("/buy", item_id="beanie")
        self.assertEqual(bought.status_code, 201, bought.get_data(as_text=True))
        body = bought.get_json()
        self.assertEqual(body["coins"], {"earned": 36, "spent": 30, "balance": 6})
        self.assertEqual(body["gear"], {"hat": "beanie"})
        self.assertEqual(body["stats"]["mascot"]["gear"], {"hat": "beanie"})

    def test_what_cannot_be_bought(self):
        self.assertEqual(self.post("/buy", item_id="nope").status_code, 400)
        self.assertEqual(self.post("/buy", item_id="wizard").status_code, 403)  # level 4
        self.assertEqual(self.post("/buy", item_id="bowtie").status_code, 409)  # 50 > 36 coins
        self.post("/buy", item_id="pencil")
        self.assertEqual(self.post("/buy", item_id="pencil").status_code, 409)  # already have it

    def test_equipping(self):
        self.assertEqual(self.post("/equip", slot="held", item_id="pencil").status_code, 403)  # not bought
        self.post("/buy", item_id="pencil")
        self.assertEqual(self.post("/equip", slot="held", item_id=None).get_json()["gear"], {})
        self.assertEqual(self.post("/equip", slot="held", item_id="pencil").get_json()["gear"], {"held": "pencil"})
        self.assertEqual(self.post("/equip", slot="hat", item_id="pencil").status_code, 400)

    def test_free_items_are_worn_without_buying(self):
        self.assertEqual(self.post("/buy", item_id="happy").status_code, 400)
        body = self.post("/equip", slot="eyes", item_id="happy").get_json()
        self.assertEqual(body["gear"], {"eyes": "happy"})
        self.assertEqual(body["coins"]["balance"], 36)
        self.assertEqual(self.post("/equip", slot="outfit", item_id="hoodie").status_code, 403)  # not free


if __name__ == "__main__":
    unittest.main()
