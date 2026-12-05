import unittest
from unittest.mock import patch

from outcome_accuracy import UNKNOWN_VERSION, summarise

OUTLINE = {"content_id": "o1", "module_id": "m1", "title": "EE3013 outline.pdf", "created_at": "2026-08-10T00:00:00"}


def ai(text, status="confirmed", ai_text=None, version="v1", completed=False, content_id="o1", module_id="m1"):
    return {"module_id": module_id, "content_id": content_id, "outcome_text": text,
            "ai_text": text if ai_text is None else ai_text, "status": status, "source": "ai",
            "prompt_version": version, "completed": completed, "created_at": "2026-08-10T00:00:01"}


def user(text, created_at="2026-08-12T00:00:00", status="confirmed", module_id="m1"):
    return {"module_id": module_id, "content_id": None, "outcome_text": text, "ai_text": None, "status": status,
            "source": "user", "prompt_version": None, "completed": False, "created_at": created_at}


class SummariseTests(unittest.TestCase):
    def test_precision_recall_and_exact(self):
        outcomes = [
            ai("Explain diffusion"),
            ai("Explain ion implantation"),
            ai("Describe CVD", ai_text="Describe chemical vapour deposition"),  # reworded
            ai("Attend all tutorials", status="dismissed"),  # junk the student dropped
            user("Explain photolithography"),  # missed
        ]
        report = summarise([OUTLINE], outcomes, {"m1": "EE3013"})
        row = report["outlines"][0]
        self.assertEqual((row["kept"], row["edited"], row["dropped"], row["added"]), (2, 1, 1, 1))
        self.assertEqual(row["precision"], 0.75)  # 3 right of 4 found
        self.assertEqual(row["recall"], 0.75)  # 3 found of 4 real
        self.assertEqual(row["exact"], 0.5)  # 2 worded right of 4
        self.assertEqual(row["module_code"], "EE3013")
        self.assertTrue(row["reviewed"])
        self.assertEqual(report["overall"]["precision"], 0.75)

    def test_untouched_outlines_are_listed_but_not_counted(self):
        other = dict(OUTLINE, content_id="o2", module_id="m2")
        outcomes = [ai("Explain diffusion"), ai("Explain CVD", status="dismissed"),
                    ai("Explain oxidation", content_id="o2", module_id="m2")]
        report = summarise([OUTLINE, other], outcomes)
        self.assertEqual((report["overall"]["outlines"], report["overall"]["outlines_not_reviewed"]), (1, 1))
        self.assertEqual(report["overall"]["precision"], 0.5)
        self.assertEqual([r["content_id"] for r in report["outlines"]], ["o1", "o2"])  # untouched last
        self.assertFalse(report["outlines"][1]["reviewed"])

    def test_ticking_one_off_counts_as_reviewed(self):
        report = summarise([OUTLINE], [ai("Explain diffusion", completed=True)])
        self.assertEqual((report["overall"]["outlines"], report["overall"]["precision"]), (1, 1.0))

    def test_whitespace_and_case_are_not_edits(self):
        report = summarise([OUTLINE], [ai("explain  Diffusion ", ai_text="Explain diffusion", completed=True)])
        self.assertEqual(report["outlines"][0]["kept"], 1)

    def test_added_outcomes_go_to_the_newest_earlier_outline(self):
        newer = dict(OUTLINE, content_id="o2", created_at="2026-09-01T00:00:00")
        outcomes = [ai("A"), ai("B", content_id="o2"),
                    user("before any outline", created_at="2026-08-01T00:00:00"),
                    user("after the first", created_at="2026-08-20T00:00:00"),
                    user("after the second", created_at="2026-09-02T00:00:00"),
                    user("dropped again", created_at="2026-09-03T00:00:00", status="dismissed")]
        rows = {r["content_id"]: r for r in summarise([OUTLINE, newer], outcomes)["outlines"]}
        self.assertEqual((rows["o1"]["added"], rows["o2"]["added"]), (1, 1))

    def test_pending_outcomes_are_not_judged(self):
        report = summarise([OUTLINE], [ai("Explain diffusion", status="pending"), ai("Explain CVD", status="dismissed")])
        row = report["outlines"][0]
        self.assertEqual((row["pending"], row["found"], row["precision"]), (1, 1, 0.0))

    def test_split_by_prompt_version(self):
        other = dict(OUTLINE, content_id="o2", module_id="m2")
        outcomes = [
            ai("A", version=None), ai("B", version=None, status="dismissed"),
            ai("C", version="v2", content_id="o2", module_id="m2"),
            ai("D", version="v2", content_id="o2", module_id="m2", completed=True),
        ]
        versions = {v["prompt_version"]: v for v in summarise([OUTLINE, other], outcomes)["by_prompt_version"]}
        self.assertEqual(versions[UNKNOWN_VERSION]["precision"], 0.5)
        self.assertEqual(versions["v2"]["precision"], 1.0)

    def test_empty(self):
        report = summarise([], [])
        self.assertEqual(report["overall"]["outlines"], 0)
        self.assertIsNone(report["overall"]["precision"])


class RouteTests(unittest.TestCase):
    def setUp(self):
        from app import app

        self.client = app.test_client()
        self.headers = {"Authorization": "Bearer t"}
        for p in (patch.dict("os.environ", {"ADMIN_EMAILS": "admin@ntu.edu.sg"}),):
            p.start()
            self.addCleanup(p.stop)

    def claims(self, email):
        return patch("auth._verify_id_token", return_value={"sub": "auth0|x", "email": email, "email_verified": True})

    def test_admin_only(self):
        with self.claims("student@e.ntu.edu.sg"):
            self.assertEqual(self.client.get("/api/outcome-accuracy", headers=self.headers).status_code, 403)

    @patch("outcome_accuracy.load", return_value={"overall": {"outlines": 0}, "by_prompt_version": [],
                                                  "outlines": [], "edits_tracked": True})
    def test_admin_gets_the_report(self, _load):
        with self.claims("admin@ntu.edu.sg"):
            res = self.client.get("/api/outcome-accuracy", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json["edits_tracked"])


class CoursePlanTests(unittest.TestCase):
    def test_new_outcomes_remember_what_the_ai_wrote(self):
        import course_plan
        from fake_supabase import FakeSupabase

        db = {"learning_outcomes": []}
        with patch("course_plan.get_supabase_admin", return_value=FakeSupabase(db)):
            course_plan.add_outcomes("m1", "o1", ["Explain diffusion"])
        [row] = db["learning_outcomes"]
        self.assertEqual(row["ai_text"], "Explain diffusion")
        self.assertTrue(row["prompt_version"].startswith("gemini"))

    def test_outcomes_still_save_before_the_migration(self):
        import course_plan
        from fake_supabase import FakeQuery, FakeSupabase

        db = {"learning_outcomes": []}
        real_execute = FakeQuery.execute

        def execute(query):
            # The old schema: inserting the new columns fails.
            if query.op == "insert" and any("ai_text" in r for r in query.payload):
                raise RuntimeError("column learning_outcomes.ai_text does not exist")
            return real_execute(query)

        with patch("course_plan.get_supabase_admin", return_value=FakeSupabase(db)), patch.object(FakeQuery, "execute", execute):
            self.assertEqual(course_plan.add_outcomes("m1", "o1", ["Explain diffusion"]), 1)
        [row] = db["learning_outcomes"]
        self.assertNotIn("ai_text", row)
        self.assertEqual(row["outcome_text"], "Explain diffusion")


if __name__ == "__main__":
    unittest.main()
