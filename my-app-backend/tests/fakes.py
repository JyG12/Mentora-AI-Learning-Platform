"""A small in-memory stand-in for the Supabase client, for route tests.

Rows live per table and filters really filter, so a test can set up a few
rows, call a route and look at what is left. Only what the tests use.
"""

from __future__ import annotations

import itertools
from unittest import mock

# The id column each table fills in on insert.
ID_COLUMNS = {
    "calendar_events": "event_id",
    "assessments": "assessment_id",
    "focus_sessions": "session_id",
    "friendships": "friendship_id",
    "study_rooms": "room_id",
}


class FakeQuery:
    def __init__(self, db: "FakeSupabase", table: str):
        self.db, self.table, self.op, self.payload, self.filters = db, table, "select", None, []
        self.negate = False

    def select(self, *_):
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, column, value):
        self.filters.append(lambda row: row.get(column) == value)
        return self

    @property
    def not_(self):
        self.negate = True
        return self

    def is_(self, column, value):
        negate, self.negate = self.negate, False
        self.filters.append(lambda row: (row.get(column) is None) != negate)
        return self

    def in_(self, column, values):
        self.filters.append(lambda row: row.get(column) in values)
        return self

    def ilike(self, column, pattern):
        # Only exact matches (no % wildcards), with LIKE's escapes undone.
        wanted = pattern.replace("\\_", "_").replace("\\\\", "\\").lower()
        self.filters.append(lambda row: (row.get(column) or "").lower() == wanted)
        return self

    def lt(self, column, value):
        self.filters.append(lambda row: (row.get(column) or "") < value)
        return self

    def gt(self, column, value):
        self.filters.append(lambda row: (row.get(column) or "") > value)
        return self

    def order(self, *_, **__):
        return self

    def limit(self, *_):
        return self

    def execute(self):
        rows = self.db.rows.setdefault(self.table, [])
        self.db.calls.append((self.table, self.op, self.payload))
        if self.op == "insert":
            new = [dict(r) for r in (self.payload if isinstance(self.payload, list) else [self.payload])]
            for row in new:
                key = ID_COLUMNS.get(self.table)
                if key and not row.get(key):
                    row[key] = f"{self.table}-{next(self.db.ids)}"
                if self.table == "calendar_events":
                    row.setdefault("source", "app")
            rows.extend(new)
            return mock.Mock(data=new)
        matched = [row for row in rows if all(f(row) for f in self.filters)]
        if self.op == "update":
            for row in matched:
                row.update(self.payload)
        elif self.op == "delete":
            self.db.rows[self.table] = [row for row in rows if row not in matched]
        return mock.Mock(data=matched)


class FakeSupabase:
    def __init__(self, **rows):
        self.rows = {table: list(items) for table, items in rows.items()}
        self.calls: list[tuple] = []
        self.ids = itertools.count(1)

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)

    def writes(self, table: str, op: str) -> list:
        return [payload for t, o, payload in self.calls if t == table and o == op]
