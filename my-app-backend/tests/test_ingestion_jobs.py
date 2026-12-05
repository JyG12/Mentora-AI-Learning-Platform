"""The background upload job: what the browser polls, and what happens when
the worker that owned a job goes away.

No database here; the supabase client is stubbed. The live path is covered by
the end-to-end upload checks.
"""

from __future__ import annotations

import unittest
from datetime import timedelta
from unittest.mock import MagicMock, patch

import ingestion_jobs


class ShapeTests(unittest.TestCase):
    def test_a_running_job_withholds_its_result(self):
        shaped = ingestion_jobs.shape(
            {"ingestion_id": "i1", "filename": "a.pdf", "status": "extracting", "result": {"markdown": "x"}}
        )
        self.assertFalse(shaped["done"])
        # Half-written results must not reach the browser as if finished.
        self.assertIsNone(shaped["result"])
        self.assertEqual(shaped["message"], "Reading your document…")

    def test_a_finished_job_carries_the_payload(self):
        shaped = ingestion_jobs.shape(
            {"ingestion_id": "i1", "filename": "a.pdf", "status": "done", "result": {"markdown": "x"}}
        )
        self.assertTrue(shaped["done"])
        self.assertEqual(shaped["result"], {"markdown": "x"})

    def test_a_failed_job_is_done_with_an_error_and_no_result(self):
        shaped = ingestion_jobs.shape(
            {"ingestion_id": "i1", "filename": "a.pdf", "status": "failed", "error": "nope", "result": {"a": 1}}
        )
        self.assertTrue(shaped["done"])
        self.assertEqual(shaped["error"], "nope")
        self.assertIsNone(shaped["result"])

    def test_every_status_has_something_to_show_the_student(self):
        for status in ("pending", "uploading", "extracting", "saving", "done", "failed"):
            shaped = ingestion_jobs.shape({"ingestion_id": "i", "filename": "f", "status": status})
            self.assertTrue(shaped["message"], status)
            self.assertEqual(shaped["done"], status in ("done", "failed"), status)


class SubmitTests(unittest.TestCase):
    """submit() is the only place a job's outcome is recorded."""

    def setUp(self):
        self.app = MagicMock()
        self.app.app_context.return_value.__enter__ = lambda *_: None
        self.app.app_context.return_value.__exit__ = lambda *a: False

    def _run_now(self, work):
        """Run on this thread so the assertions are deterministic."""
        with patch.object(ingestion_jobs._pool, "submit", side_effect=lambda fn: fn()):
            with patch.object(ingestion_jobs, "update") as update:
                ingestion_jobs.submit(self.app, "i1", work)
        return update

    def test_success_stores_the_result_and_the_content_id(self):
        update = self._run_now(lambda _id: {"markdown": "x", "content_id": "c1"})
        update.assert_called_once()
        kwargs = update.call_args.kwargs
        self.assertEqual(kwargs["status"], "done")
        self.assertEqual(kwargs["content_id"], "c1")
        self.assertEqual(kwargs["result"], {"markdown": "x", "content_id": "c1"})

    def test_a_raising_job_is_recorded_as_failed(self):
        def boom(_id):
            raise RuntimeError("the AI fell over")

        update = self._run_now(boom)
        kwargs = update.call_args.kwargs
        self.assertEqual(kwargs["status"], "failed")
        # The browser is polling; the message is the only way it learns why.
        self.assertIn("fell over", kwargs["error"])

    def test_a_failure_with_no_message_still_says_something(self):
        def boom(_id):
            raise RuntimeError("")

        update = self._run_now(boom)
        self.assertTrue(update.call_args.kwargs["error"])


class SweepTests(unittest.TestCase):
    def test_only_unfinished_jobs_older_than_the_cutoff_are_swept(self):
        client = MagicMock()
        chain = client.table.return_value.update.return_value.lt.return_value.not_.in_.return_value
        chain.execute.return_value.data = [{"ingestion_id": "i1"}]
        with patch.object(ingestion_jobs, "get_supabase_admin", return_value=client):
            self.assertEqual(ingestion_jobs.sweep_stale(), 1)
        client.table.assert_called_with("ingestions")
        # Finished jobs must never be reopened as failures.
        self.assertEqual(client.table.return_value.update.return_value.lt.return_value.not_.in_.call_args.args[1],
                         ["done", "failed"])

    def test_a_broken_sweep_is_not_fatal(self):
        with patch.object(ingestion_jobs, "get_supabase_admin", side_effect=RuntimeError("db down")):
            self.assertEqual(ingestion_jobs.sweep_stale(), 0)

    def test_sweeping_is_rate_limited(self):
        with patch.object(ingestion_jobs, "sweep_stale") as sweep:
            ingestion_jobs._last_sweep = ingestion_jobs._now() - timedelta(hours=1)
            ingestion_jobs.maybe_sweep()
            ingestion_jobs.maybe_sweep()
            ingestion_jobs.maybe_sweep()
            # However often the browser polls, the sweep runs at most once.
            sweep.assert_called_once()


if __name__ == "__main__":
    unittest.main()
