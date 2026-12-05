"""Inbox API contracts and ownership checks without a live database."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask
from routes.notifications import bp

OWN = '00000000-0000-0000-0000-000000000001'
OTHER = '00000000-0000-0000-0000-000000000002'


class Query:
    def __init__(self, rows):
        self.rows, self.filters = rows, []
        self.operation, self.payload = 'select', None
        self.bounds = None

    def select(self, *_):
        return self

    def eq(self, key, value):
        self.filters.append(lambda row: row.get(key) == value)
        return self

    def is_(self, key, value):
        assert value == 'null'
        self.filters.append(lambda row: row.get(key) is None)
        return self

    def order(self, *args, **kwargs):
        return self

    def range(self, start, end):
        self.bounds = (start, end)
        return self

    def update(self, payload):
        self.operation, self.payload = 'update', payload
        return self

    def delete(self):
        self.operation = 'delete'
        return self

    def execute(self):
        found = [r for r in self.rows if all(f(r) for f in self.filters)]
        if self.operation == 'update':
            for row in found:
                row.update(self.payload)
        elif self.operation == 'delete':
            for row in found:
                self.rows.remove(row)
        if self.bounds:
            start, end = self.bounds
            found = found[start:end + 1]
        return SimpleNamespace(data=found)


class Notifications(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(bp)
        self.client = app.test_client()
        self.rows = [
            dict(notification_id=OWN, user_id='alice', read_at=None),
            dict(notification_id=OTHER, user_id='bob', read_at=None),
        ]
        database = SimpleNamespace(table=lambda name: Query(self.rows))
        self.db = patch('routes.notifications.get_supabase_admin', return_value=database)
        self.db.start()
        self.addCleanup(self.db.stop)
        token = patch('auth._verify_id_token', return_value={'sub': 'alice', 'email_verified': True})
        token.start()
        self.addCleanup(token.stop)
        self.headers = {'Authorization': 'Bearer test'}

    def call(self, method, suffix='', **kwargs):
        return self.client.open('/api/notifications' + suffix, method=method,
                                headers=self.headers, **kwargs)

    def test_auth_required_for_every_operation(self):
        for method, suffix in [('GET', ''), ('PATCH', '/read-all'),
                               ('PATCH', '/' + OWN + '/read'), ('DELETE', '/' + OWN)]:
            self.assertEqual(self.client.open('/api/notifications' + suffix, method=method).status_code, 401)

    def test_list_only_own_rows_and_no_cache(self):
        response = self.call('GET')
        self.assertEqual([r['notification_id'] for r in response.json['notifications']], [OWN])
        self.assertEqual(response.headers['Cache-Control'], 'no-store')

    def test_cross_user_mutations_are_not_found(self):
        self.assertEqual(self.call('PATCH', '/' + OTHER + '/read').status_code, 404)
        self.assertEqual(self.call('DELETE', '/' + OTHER).status_code, 404)
        self.assertEqual(len(self.rows), 2)
        self.assertIsNone(self.rows[1]['read_at'])

    def test_mark_read_is_idempotent_and_unread_filter(self):
        self.assertEqual(self.call('PATCH', '/' + OWN + '/read').status_code, 200)
        timestamp = self.rows[0]['read_at']
        self.call('PATCH', '/' + OWN + '/read')
        self.assertEqual(self.rows[0]['read_at'], timestamp)
        self.assertEqual(self.call('GET', '?unread=true').json['notifications'], [])

    def test_mark_all_and_dismiss_preserve_other_user(self):
        self.assertEqual(self.call('PATCH', '/read-all').status_code, 204)
        self.assertIsNotNone(self.rows[0]['read_at'])
        self.assertIsNone(self.rows[1]['read_at'])
        self.assertEqual(self.call('DELETE', '/' + OWN).status_code, 204)
        self.assertEqual(self.rows[0]['notification_id'], OTHER)

    def test_invalid_inputs(self):
        for suffix in ['?limit=0', '?limit=101', '?offset=-1', '?unread=yes', '?limit=x']:
            self.assertEqual(self.call('GET', suffix).status_code, 400)
        self.assertEqual(self.call('DELETE', '/bad-id').status_code, 400)

    def test_pagination(self):
        self.rows.append(dict(notification_id='third', user_id='alice', read_at=None))
        self.assertTrue(self.call('GET', '?limit=1').json['has_more'])
        result = self.call('GET', '?limit=1&offset=1').json
        self.assertEqual(result['notifications'][0]['notification_id'], 'third')
        self.assertFalse(result['has_more'])

    def test_database_failure_is_json(self):
        with patch('routes.notifications.get_supabase_admin', side_effect=RuntimeError('offline')):
            with self.assertLogs(level='ERROR'):
                response = self.call('GET')
        self.assertEqual(response.status_code, 502)
        self.assertIn('error', response.json)
