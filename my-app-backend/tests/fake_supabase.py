"""An in-memory stand-in for the supabase client, for route tests.

Just enough of the query builder: eq / neq / in_ filters are honoured,
ordering and limits are accepted and ignored, and inserted rows get an id
named after their table's key.
"""

from types import SimpleNamespace

ID_KEYS = {
    "calendar_events": "event_id",
    "academic_semesters": "semester_id",
    "assessments": "assessment_id",
    "learning_outcomes": "outcome_id",
}


class FakeQuery:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.op, self.payload = db, table, [], "select", None

    def select(self, *_a, **_k):
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def eq(self, column, value):
        self.filters.append(lambda row: row.get(column) == value)
        return self

    def neq(self, column, value):
        self.filters.append(lambda row: row.get(column) != value)
        return self

    def is_(self, column, value):
        self.filters.append(lambda row: row.get(column) is None if value == "null" else row.get(column) == value)
        return self

    def lt(self, column, value):
        self.filters.append(lambda row: row.get(column) is not None and row.get(column) < value)
        return self

    def in_(self, column, values):
        self.filters.append(lambda row: row.get(column) in values)
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def upsert(self, payload, on_conflict="", ignore_duplicates=False):
        self.op, self.payload = "upsert", payload
        self.keys, self.ignore = [k.strip() for k in on_conflict.split(",") if k.strip()], ignore_duplicates
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def _new(self, rows, items):
        key = ID_KEYS.get(self.table, "id")
        new = []
        for item in items:
            row = dict(item)
            row.setdefault(key, "00000000-0000-0000-0000-%012d" % (len(rows) + len(new)))
            new.append(row)
        rows.extend(new)
        return new

    def execute(self):
        rows = self.db.setdefault(self.table, [])
        items = self.payload if isinstance(self.payload, list) else [self.payload]
        if self.op == "insert":
            return SimpleNamespace(data=self._new(rows, items))
        if self.op == "upsert":
            out = []
            for item in items:
                match = next((r for r in rows if self.keys and all(r.get(k) == item.get(k) for k in self.keys)), None)
                if match is None:
                    out += self._new(rows, [item])
                elif not self.ignore:
                    match.update(item)
                    out.append(match)
            return SimpleNamespace(data=out)
        matched = [r for r in rows if all(f(r) for f in self.filters)]
        if self.op == "update":
            for r in matched:
                r.update(self.payload)
        if self.op == "delete":
            self.db[self.table] = [r for r in rows if r not in matched]
        return SimpleNamespace(data=matched)


class FakeSupabase:
    def __init__(self, db):
        self.db = db

    def table(self, name):
        return FakeQuery(self.db, name)
