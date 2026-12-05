import unittest
from unittest import mock

from flask import Flask

import auth
import google_calendar as gcal
import google_sync
from routes import calendar

EVENT_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ID = "22222222-2222-4222-8222-222222222222"
USER_ID = "auth0|u1"


class FakeQuery:
    """Just enough of the Supabase query builder for calendar_events."""

    def __init__(self, store, op="select"):
        self.store, self.op, self.filters = store, op, []

    def select(self, *_):
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, column, value):
        self.filters.append(lambda row: row.get(column) == value)
        return self

    def in_(self, column, values):
        self.filters.append(lambda row: row.get(column) in values)
        return self

    def lt(self, column, value):
        self.filters.append(lambda row: row.get(column, "") < value)
        return self

    def gt(self, column, value):
        self.filters.append(lambda row: row.get(column, "") > value)
        return self

    def execute(self):
        matched = [row for row in self.store.rows if all(f(row) for f in self.filters)]
        if self.op == "delete":
            self.store.rows = [row for row in self.store.rows if row not in matched]
            if self.store.delete_raises:
                raise RuntimeError("the answer was lost")
        return mock.Mock(data=matched)


class FakeSupabase:
    def __init__(self, rows, delete_raises=False, delete_lands=True):
        self.rows, self.delete_raises, self.delete_lands = rows, delete_raises, delete_lands

    def table(self, _name):
        query = FakeQuery(self)
        if self.delete_raises and not self.delete_lands:
            query.delete = mock.Mock(side_effect=RuntimeError("never sent"))
        return query


def app_row(**overrides):
    row = {"event_id": EVENT_ID, "user_id": USER_ID, "source": "app", "google_event_id": "g1"}
    row.update(overrides)
    return row


class DeleteEventTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(calendar.bp)
        self.client = app.test_client()
        claims = {"sub": USER_ID, "email_verified": True}
        for patcher in (
            mock.patch.object(auth, "_bearer_token", return_value="token"),
            mock.patch.object(auth, "_verify_id_token", return_value=claims),
            mock.patch.object(google_sync, "push_delete", return_value={"synced": True, "connected": True}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def delete(self, supabase):
        with mock.patch.object(calendar, "get_supabase_admin", return_value=supabase):
            return self.client.delete(f"/api/calendar/events/{EVENT_ID}")

    def test_deletes_the_row_and_tells_google(self):
        supabase = FakeSupabase([app_row()])
        response = self.delete(supabase)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(), {"deleted": EVENT_ID, "google": {"synced": True, "connected": True}}
        )
        self.assertEqual(supabase.rows, [])
        google_sync.push_delete.assert_called_once_with(USER_ID, "g1")

    def test_an_error_after_the_row_is_gone_is_still_a_success(self):
        response = self.delete(FakeSupabase([app_row()], delete_raises=True))
        self.assertEqual(response.status_code, 200)
        google_sync.push_delete.assert_called_once_with(USER_ID, "g1")

    def test_an_error_that_left_the_row_is_reported(self):
        supabase = FakeSupabase([app_row()], delete_raises=True, delete_lands=False)
        response = self.delete(supabase)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(len(supabase.rows), 1)
        google_sync.push_delete.assert_not_called()

    def test_an_imported_event_is_refused(self):
        supabase = FakeSupabase([app_row(source="google")])
        self.assertEqual(self.delete(supabase).status_code, 403)
        self.assertEqual(len(supabase.rows), 1)

    def test_a_missing_event_is_not_found(self):
        self.assertEqual(self.delete(FakeSupabase([])).status_code, 404)
        google_sync.push_delete.assert_not_called()


def ours(google_id, app_id):
    return {
        "id": google_id,
        "extendedProperties": {
            "private": {gcal.APP_MARKER_KEY: gcal.APP_MARKER_VALUE, gcal.APP_EVENT_ID_KEY: app_id}
        },
    }


class RemoveOrphansTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)

    def test_reconcile_hands_over_ours_that_matched_no_row(self):
        start, end = gcal.parse_instant("2026-09-01T00:00:00Z"), gcal.parse_instant("2026-10-01T00:00:00Z")
        times = {"start": {"dateTime": "2026-09-24T09:00:00Z"}, "end": {"dateTime": "2026-09-24T10:00:00Z"}}
        kept = app_row(
            title="(no title)",
            description=None,
            location=None,
            starts_at="2026-09-24T09:00:00+00:00",
            ends_at="2026-09-24T10:00:00+00:00",
            all_day=False,
            color_id=None,
        )
        events = [{**ours("g1", EVENT_ID), **times}, {**ours("g2", OTHER_ID), **times}]
        supabase = FakeSupabase([kept])
        with self.app.app_context(), mock.patch.object(google_sync, "get_supabase_admin", return_value=supabase):
            orphans = google_sync._reconcile(USER_ID, {}, events, start, end)
        self.assertEqual([event["id"] for event in orphans], ["g2"])
        self.assertEqual(supabase.rows, [kept])

    def remove(self, rows, events):
        with (
            self.app.app_context(),
            mock.patch.object(google_sync, "get_supabase_admin", return_value=FakeSupabase(rows)),
            mock.patch.object(gcal, "delete_event") as delete_event,
        ):
            google_sync._remove_orphans(USER_ID, "token", events)
        return [call.args[1] for call in delete_event.call_args_list]

    def test_removes_an_event_whose_row_was_deleted(self):
        self.assertEqual(self.remove([], [ours("g1", EVENT_ID)]), ["g1"])

    def test_keeps_an_event_whose_row_survives_under_any_account(self):
        rows = [app_row(user_id="auth0|someone-else", google_event_id=None)]
        self.assertEqual(self.remove(rows, [ours("g1", EVENT_ID), ours("g2", OTHER_ID)]), ["g2"])

    def test_leaves_an_event_with_no_usable_id_alone(self):
        self.assertEqual(self.remove([], [ours("g1", "not-an-id"), {"id": "g2"}]), [])


if __name__ == "__main__":
    unittest.main()
