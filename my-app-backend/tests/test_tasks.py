"""Task API ownership, persistence, input validation, and retry-safe imports."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from flask import Flask
from routes.tasks import bp


class Query:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.mode = 'select'
        self.payload = None
        self.bounds = None

    def select(self, *_):
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def order(self, *_):
        return self

    def range(self, start, end):
        self.bounds = start, end
        return self

    def insert(self, payload):
        self.mode, self.payload = 'insert', payload
        return self

    def update(self, payload):
        self.mode, self.payload = 'update', payload
        return self

    def delete(self):
        self.mode = 'delete'
        return self

    def upsert(self, rows, *, on_conflict, ignore_duplicates):
        assert on_conflict == 'task_id' and ignore_duplicates
        self.mode, self.payload = 'upsert', rows
        return self

    def execute(self):
        found = [r for r in self.rows if all(r.get(k) == v for k, v in self.filters)]
        if self.mode in ('insert', 'upsert'):
            found = []
            for row in ([self.payload] if self.mode == 'insert' else self.payload):
                if self.mode == 'upsert' and any(r['task_id'] == row['task_id'] for r in self.rows):
                    continue
                row = {'task_id': str(uuid4()), 'meta': '', 'completed': False, **row}
                self.rows.append(row)
                found.append(row)
        elif self.mode == 'update':
            for row in found:
                row.update(self.payload)
        elif self.mode == 'delete':
            for row in found:
                self.rows.remove(row)
        if self.bounds:
            start, end = self.bounds
            found = found[start:end + 1]
        return SimpleNamespace(data=found)


class Tasks(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(bp)
        self.client = app.test_client()
        self.owner = str(uuid4())
        self.other = str(uuid4())
        self.rows = [dict(task_id=self.owner, user_id='alice', title='Study', completed=False),
                     dict(task_id=self.other, user_id='bob', title='Private', completed=False)]
        self.subject = 'alice'
        database = patch('routes.tasks.get_supabase_admin', return_value=SimpleNamespace(table=lambda _: Query(self.rows)))
        database.start()
        self.addCleanup(database.stop)
        token = patch('auth._verify_id_token', side_effect=lambda _: {'sub': self.subject, 'email_verified': True})
        token.start()
        self.addCleanup(token.stop)

    def call(self, method='GET', suffix='', **kwargs):
        return self.client.open('/api/tasks' + suffix, method=method,
                                headers={'Authorization': 'Bearer test'}, **kwargs)

    def test_all_endpoints_require_login(self):
        for method, suffix in [('GET', ''), ('POST', ''), ('PATCH', '/' + self.owner),
                               ('DELETE', '/' + self.owner), ('POST', '/import')]:
            self.assertEqual(self.client.open('/api/tasks' + suffix, method=method).status_code, 401)

    def test_list_is_private(self):
        response = self.call()
        self.assertEqual([r['task_id'] for r in response.json['tasks']], [self.owner])
        self.assertNotIn('user_id', response.json['tasks'][0])
        self.assertEqual(response.headers['Cache-Control'], 'no-store')

    def test_tick_survives_fresh_request_and_can_be_unticked(self):
        self.assertEqual(self.call('PATCH', '/' + self.owner, json={'completed': True}).status_code, 200)
        self.assertTrue(self.call().json['tasks'][0]['completed'])
        self.call('PATCH', '/' + self.owner, json={'completed': False})
        self.assertFalse(self.call().json['tasks'][0]['completed'])

    def test_create_edit_delete(self):
        response = self.call('POST', json={'title': ' New task '})
        self.assertEqual(response.status_code, 201)
        task = response.json['task']
        self.assertEqual(task['title'], 'New task')
        self.assertFalse(task['completed'])
        path = '/' + task['task_id']
        self.assertEqual(self.call('PATCH', path, json={'title': 'Edited'}).json['task']['title'], 'Edited')
        self.assertEqual(self.call('DELETE', path).status_code, 204)
        self.assertNotIn(task['task_id'], [r['task_id'] for r in self.call().json['tasks']])

    def test_cross_account_changes_are_rejected(self):
        self.assertEqual(self.call('PATCH', '/' + self.other, json={'completed': True}).status_code, 404)
        self.assertEqual(self.call('DELETE', '/' + self.other).status_code, 404)
        self.assertFalse(self.rows[1]['completed'])
        self.assertEqual(len(self.rows), 2)

    def test_validation_prevents_overposting_and_bad_types(self):
        for body in [{'title': ''}, {'title': 'x' * 501}, {'title': 1}, {'title': 'x', 'user_id': 'bob'},
                     {'title': 'x', 'completed': 'false'}, [], {}, {'meta': 'only'}]:
            self.assertEqual(self.call('POST', json=body).status_code, 400)
        for body in [{}, {'task_id': self.other}, {'completed': 1}]:
            self.assertEqual(self.call('PATCH', '/' + self.owner, json=body).status_code, 400)
        self.assertEqual(self.call('DELETE', '/not-a-uuid').status_code, 400)

    def test_pagination_and_validation(self):
        self.call('POST', json={'title': 'Second'})
        first = self.call(suffix='?limit=1').json
        self.assertTrue(first['has_more'])
        second = self.call(suffix='?limit=1&offset=1').json
        self.assertEqual(second['tasks'][0]['title'], 'Second')
        self.assertFalse(second['has_more'])
        for suffix in ['?limit=0', '?limit=101', '?offset=-1', '?limit=x']:
            self.assertEqual(self.call(suffix=suffix).status_code, 400)

    def test_import_retries_preserve_existing_completion(self):
        body = {'tasks': [{'id': 'legacy', 't': 'Old task', 'meta': '25m', 'done': True}]}
        self.assertEqual(self.call('POST', '/import', json=body).status_code, 204)
        imported = self.rows[-1]
        self.assertTrue(imported['completed'])
        self.call('PATCH', '/' + imported['task_id'], json={'completed': False})
        self.call('POST', '/import', json=body)
        self.assertEqual(len(self.rows), 3)
        self.assertFalse(imported['completed'])
        self.subject = 'bob'
        self.call('POST', '/import', json=body)
        self.assertNotEqual(self.rows[-1]['task_id'], imported['task_id'])

    def test_invalid_import_does_not_partially_write(self):
        good = {'id': 'old', 't': 'Old', 'meta': '', 'done': True}
        for tasks in [[good, {'id': 'bad'}], [good, good], [], [good] * 501]:
            self.assertEqual(self.call('POST', '/import', json={'tasks': tasks}).status_code, 400)
        self.assertEqual(len(self.rows), 2)

    def test_database_failure_is_json(self):
        with patch('routes.tasks.get_supabase_admin', side_effect=RuntimeError('offline')):
            with self.assertLogs(level='ERROR'):
                response = self.call()
        self.assertEqual(response.status_code, 502)
        self.assertIn('error', response.json)
