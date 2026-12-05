import unittest
from unittest import mock

from flask import Flask, g

import auth
from routes import classrooms

USER = "auth0|u1"


class ModuleIcon(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.db = mock.MagicMock()
        for p in (
            mock.patch.object(classrooms, "get_supabase_admin", return_value=self.db),
            mock.patch.object(classrooms.ingest, "user_module", return_value={"module_id": "m1"}),
            mock.patch.object(classrooms, "_one", return_value={"module_id": "m1"}),
        ):
            p.start()
            self.addCleanup(p.stop)

    def patch(self, body):
        with self.app.test_request_context(json=body, method="PATCH"):
            g.user_id = USER
            response = classrooms.update_classroom.__wrapped__("m1")
            return response if isinstance(response, tuple) else (response, response.status_code)

    def saved(self):
        return self.db.table.return_value.update.call_args.args[0]

    def test_a_known_icon_is_saved(self):
        _, status = self.patch({"icon": "flask"})
        self.assertEqual(status, 200)
        self.assertEqual(self.saved(), {"icon": "flask"})

    def test_an_empty_icon_goes_back_to_the_default(self):
        self.patch({"icon": ""})
        self.assertEqual(self.saved(), {"icon": None})

    def test_an_unknown_icon_is_refused(self):
        _, status = self.patch({"icon": "rocket"})
        self.assertEqual(status, 400)
        self.db.table.return_value.update.assert_not_called()


class Mascot(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.db = mock.MagicMock()
        self.db.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [{"mascot": "lion:teal"}]
        for p in (
            mock.patch.object(auth, "get_supabase_admin", return_value=self.db),
            mock.patch.object(auth, "_profile_row", return_value={}),
            mock.patch.object(auth, "_user_payload", return_value={}),
        ):
            p.start()
            self.addCleanup(p.stop)

    def patch(self, body):
        with self.app.test_request_context(json=body, method="PATCH"):
            g.user = {"sub": USER}
            g.user_id = USER
            response = auth.update_me.__wrapped__()
            return response if isinstance(response, tuple) else (response, response.status_code)

    def test_a_mascot_and_colour_are_saved(self):
        _, status = self.patch({"mascot": "lion:teal"})
        self.assertEqual(status, 200)
        self.assertEqual(self.db.table.return_value.update.call_args.args[0], {"mascot": "lion:teal"})

    def test_an_unknown_colour_is_refused(self):
        _, status = self.patch({"mascot": "lion:purple"})
        self.assertEqual(status, 400)

    def test_an_unknown_mascot_is_refused(self):
        _, status = self.patch({"mascot": "dragon:lime"})
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
