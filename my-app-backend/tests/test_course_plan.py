import unittest
from types import SimpleNamespace
from unittest import mock

import course_plan
import gemini


class FakeQuery:
    def __init__(self, db, table):
        self.db, self.table, self.op, self.payload, self.filters = db, table, "select", None, []

    def select(self, *args, **kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, *args):
        return self

    def insert(self, rows):
        self.op, self.payload = "insert", rows
        return self

    def upsert(self, rows, **kwargs):
        self.op, self.payload = "upsert", rows
        return self

    def update(self, row):
        self.op, self.payload = "update", row
        return self

    def delete(self):
        self.op = "delete"
        return self

    def execute(self):
        self.db.calls.append((self.table, self.op, self.payload, dict(self.filters)))
        if self.op == "select":
            return SimpleNamespace(data=self.db.rows.get(self.table, []))
        if self.op == "update" and self.table in self.db.update_result:
            return SimpleNamespace(data=self.db.update_result[self.table])
        payload = self.payload if isinstance(self.payload, list) else [self.payload] if self.payload else []
        return SimpleNamespace(data=payload)


class FakeDB:
    def __init__(self, rows=None, update_result=None):
        self.rows, self.update_result, self.calls = rows or {}, update_result or {}, []

    def table(self, name):
        return FakeQuery(self, name)

    def writes(self, table, op):
        return [c for c in self.calls if c[0] == table and c[1] == op]


class SavePlanTests(unittest.TestCase):
    def test_confirmed_rows_kept_and_values_sanitised(self):
        db = FakeDB(rows={
            "module_weeks": [{"teaching_week": 2, "confirmed": True}],
            "assessments": [{"name": "Midterm"}],  # confirmed, survives the delete
        })
        plan = {
            "weeks": [
                {"teaching_week": 1, "lecture_topic": " Intro ", "tutorial_topic": ""},
                {"teaching_week": 2, "lecture_topic": "overwrites the student"},
                {"teaching_week": 14, "lecture_topic": "out of range"},
                {"teaching_week": 1, "lecture_topic": "duplicate"},
            ],
            "assessments": [
                {"name": "Midterm", "kind": "midterm"},
                {"name": "Quiz 1", "kind": "Weird", "teaching_week": 20, "due_date": "Week 5", "weight_percent": 150},
            ],
            "outcomes": [],
        }
        with mock.patch.object(course_plan, "get_supabase_admin", return_value=db):
            saved = course_plan.save_plan("m1", "c1", plan)

        (week_upsert,) = db.writes("module_weeks", "upsert")
        self.assertEqual(week_upsert[2], [{
            "module_id": "m1", "teaching_week": 1, "lecture_topic": "Intro", "tutorial_topic": None,
            "source_content_id": "c1", "confirmed": False,
        }])
        self.assertEqual(db.writes("assessments", "delete")[0][3], {"module_id": "m1", "confirmed": False})
        (inserted,) = db.writes("assessments", "insert")
        self.assertEqual(inserted[2], [{
            "module_id": "m1", "name": "Quiz 1", "kind": "other", "teaching_week": None,
            "due_date": None, "weight_percent": None, "format": None, "source_content_id": "c1", "confirmed": False,
        }])
        self.assertEqual((saved["weeks"], saved["assessments"]), (1, 1))


class WeightTests(unittest.TestCase):
    def test_two_decimal_places(self):
        self.assertEqual(course_plan.valid_weight(12.345), 12.35)
        self.assertEqual(course_plan.valid_weight(33.33), 33.33)
        self.assertEqual(course_plan.valid_weight(40), 40.0)

    def test_out_of_range_or_not_a_number(self):
        self.assertIsNone(course_plan.valid_weight(100.01))
        self.assertIsNone(course_plan.valid_weight(-1))
        self.assertIsNone(course_plan.valid_weight("12.5"))
        self.assertIsNone(course_plan.valid_weight(True))


class AnalyseUploadTests(unittest.TestCase):
    def analyse(self, content_type, filename_week, ai):
        db = FakeDB(rows={"module_weeks": [{"teaching_week": 4, "lecture_topic": "Control charts"}]})
        with mock.patch.object(course_plan, "get_supabase_admin", return_value=db), \
                mock.patch.object(gemini, "analyse_upload", return_value=ai) as call:
            result = course_plan.analyse_upload("m1", "c1", content_type, "file.pdf", "text", filename_week)
        return db, result, call

    def test_lecture_uses_ai_week_and_links_lecture_column(self):
        db, result, call = self.analyse(
            "lecture_notes", None,
            {"teaching_week": 4, "summary": "About charts.", "question_types": ["mcq"], "question_trends": "x"},
        )
        self.assertEqual(call.call_args.args[3][0]["teaching_week"], 4)  # the plan is passed to the AI
        (update,) = db.writes("module_contents", "update")
        self.assertEqual(update[2], {"summary": "About charts.", "week_number": 4, "week_to": None, "question_types": [], "question_trends": None})
        (link,) = db.writes("module_weeks", "upsert")
        self.assertEqual(link[2], {"module_id": "m1", "teaching_week": 4, "lecture_content_id": "c1"})
        self.assertEqual(result["linked_week"], 4)

    def test_filename_week_wins_and_tutorial_keeps_question_types(self):
        db, result, _ = self.analyse(
            "tutorial", 7,
            {"teaching_week": 3, "summary": "S", "question_types": ["Calc", "calc", " proof "], "question_trends": "T"},
        )
        self.assertEqual(result["week_number"], 7)
        self.assertEqual(result["question_types"], ["Calc", "proof"])
        self.assertEqual(db.writes("module_weeks", "upsert")[0][2]["tutorial_content_id"], "c1")

    def test_past_paper_without_week_is_not_linked(self):
        db, result, _ = self.analyse(
            "final", None, {"teaching_week": None, "summary": "S", "question_types": ["essay"], "question_trends": ""}
        )
        self.assertEqual(db.writes("module_weeks", "upsert"), [])
        self.assertIsNone(result["linked_week"])
        self.assertEqual(result["question_types"], ["essay"])


class UploadHookTests(unittest.TestCase):
    def setUp(self):
        import app
        from routes import upload
        self.upload, self.app = upload, app.app

    def read(self, content_type, **patches):
        stored = {"module_id": "m1", "content_id": "c1", "week_number": None}
        with self.app.app_context(), mock.patch.object(gemini, "is_configured", return_value=True), \
                mock.patch.multiple(course_plan, **patches):
            return self.upload._read_into_plan(stored, content_type, "outline.pdf", "# text")

    def test_outline_failure_is_reported_not_raised(self):
        failing = mock.Mock(side_effect=gemini.GeminiError("The AI is busy right now.", 429))
        result = self.read("course_outline", build_from_outline=failing)
        self.assertFalse(result["plan_built"])
        self.assertIn("could not be built", result["plan_error"])

    def test_outline_success(self):
        result = self.read("course_outline", build_from_outline=mock.Mock(return_value={"weeks": 13}))
        self.assertEqual(result, {"plan_built": True, "plan": {"weeks": 13}})

    def test_analysis_updates_week(self):
        analysis = {"week_number": 5, "summary": "S"}
        result = self.read("lecture_notes", analyse_upload=mock.Mock(return_value=analysis))
        self.assertEqual((result["analysed"], result["week_number"]), (True, 5))


class PatchRouteTests(unittest.TestCase):
    def setUp(self):
        import app
        import auth
        claims = {"sub": "auth0|me", "email_verified": True}
        patches = [
            mock.patch.object(auth, "_verify_id_token", return_value=claims),
            mock.patch("ingest.user_module", return_value={"module_id": "m1"}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.client = app.app.test_client()
        self.headers = {"Authorization": "Bearer t"}

    def patch(self, url, body, db):
        with mock.patch("routes.plan.get_supabase_admin", return_value=db):
            return self.client.patch(url, json=body, headers=self.headers)

    def test_week_edit_sends_only_that_field_and_confirms(self):
        db = FakeDB()
        resp = self.patch("/api/classrooms/m1/plan/weeks/3", {"lecture_topic": " Sampling "}, db)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(db.writes("module_weeks", "upsert")[0][2],
                         {"module_id": "m1", "teaching_week": 3, "lecture_topic": "Sampling", "confirmed": True})

    def test_week_out_of_range(self):
        self.assertEqual(self.patch("/api/classrooms/m1/plan/weeks/14", {"confirmed": True}, FakeDB()).status_code, 400)

    def test_assessment_due_date_and_explicit_unconfirm(self):
        aid = "00000000-0000-0000-0000-000000000001"
        row = {"assessment_id": aid, "name": "Quiz 1", "kind": "quiz", "due_date": "2026-10-13", "confirmed": False}
        db = FakeDB(update_result={"assessments": [row]})
        resp = self.patch(f"/api/classrooms/m1/plan/assessments/{aid}", {"due_date": "2026-10-13", "confirmed": False}, db)
        self.assertEqual(resp.status_code, 200)
        (update,) = db.writes("assessments", "update")
        self.assertEqual(update[2], {"due_date": "2026-10-13", "confirmed": False})
        self.assertEqual(update[3], {"assessment_id": aid, "module_id": "m1"})

    def test_assessment_bad_date_and_missing_row(self):
        aid = "00000000-0000-0000-0000-000000000001"
        self.assertEqual(self.patch(f"/api/classrooms/m1/plan/assessments/{aid}", {"due_date": "13 Oct"}, FakeDB()).status_code, 400)
        missing = FakeDB(update_result={"assessments": []})
        self.assertEqual(self.patch(f"/api/classrooms/m1/plan/assessments/{aid}", {"confirmed": True}, missing).status_code, 404)
        self.assertEqual(self.patch("/api/classrooms/m1/plan/assessments/not-a-uuid", {"confirmed": True}, FakeDB()).status_code, 404)

    def test_other_users_classroom(self):
        with mock.patch("ingest.user_module", return_value=None):
            resp = self.patch("/api/classrooms/m2/plan/weeks/3", {"confirmed": True}, FakeDB())
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
