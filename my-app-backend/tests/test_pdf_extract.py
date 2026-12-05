"""Reading a long PDF as runs of pages, and what rides along with it: the
progress a polling browser is shown, and embedding calls that stay in budget.

No network here; Gemini's transcription call is stubbed.
"""

from __future__ import annotations

import io
import threading
import unittest
from unittest.mock import MagicMock, patch

from google.genai import errors
from pypdf import PdfReader, PdfWriter

import gemini
import ingestion_jobs
import pdf_split

PDF = "application/pdf"


def a_pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for number in range(pages):
        # A distinct width per page, so a test can tell which pages a run holds.
        writer.add_blank_page(width=100 + number, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def first_width(data: bytes) -> int:
    return int(PdfReader(io.BytesIO(data)).pages[0].mediabox.width)


def busy() -> errors.APIError:
    return errors.APIError(429, {"error": {"code": 429, "message": "busy", "status": "RESOURCE_EXHAUSTED"}})


class SplitTests(unittest.TestCase):
    def test_runs_cover_every_page_once_in_order(self):
        batches = pdf_split.split(a_pdf(14), 6, 10**9)
        self.assertEqual([(b.first, b.last) for b in batches], [(1, 6), (7, 12), (13, 14)])
        self.assertEqual([len(PdfReader(io.BytesIO(b.data)).pages) for b in batches], [6, 6, 2])
        self.assertEqual([first_width(b.data) for b in batches], [100, 106, 112])

    def test_a_run_that_is_too_large_is_halved(self):
        whole = len(pdf_split.split(a_pdf(8), 8, 10**9)[0].data)
        batches = pdf_split.split(a_pdf(8), 8, whole - 1)
        self.assertGreater(len(batches), 1)
        self.assertEqual(batches[0].first, 1)
        self.assertEqual(batches[-1].last, 8)
        for before, after in zip(batches, batches[1:]):
            self.assertEqual(after.first, before.last + 1)

    def test_one_page_that_cannot_fit_says_which(self):
        with self.assertRaises(pdf_split.PdfSplitError) as raised:
            pdf_split.split(a_pdf(2), 6, 10)
        self.assertIn("Page 1", str(raised.exception))

    def test_a_file_that_is_not_a_pdf_is_refused(self):
        with self.assertRaises(pdf_split.PdfSplitError):
            pdf_split.split(b"not a pdf", 6, 10**9)


@patch.object(gemini, "EXTRACT_PAUSE_SECONDS", 0.01)
@patch.object(gemini, "EXTRACT_PAUSE_MAX_SECONDS", 0.02)
@patch.object(gemini, "_client", MagicMock())
class BatchedExtractionTests(unittest.TestCase):
    def setUp(self):
        # The throttle is shared by every upload; start each test with a fresh one.
        patcher = patch.object(gemini, "_throttle", gemini._Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_short_pdf_is_still_one_call(self):
        with patch.object(gemini, "_transcribe", return_value=("<!-- page 1 -->\nA\n<!-- page 2 -->\nB", False)) as call:
            result = gemini.extract_document(a_pdf(gemini.PAGES_PER_BATCH), PDF, "short.pdf")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(result["pages"], 2)

    def test_pages_are_renumbered_and_joined_in_order(self):
        release_first = threading.Event()

        def transcribe(_client, part, _budget=None):
            width = first_width(part.inline_data.data)
            if width == 100:
                # Hold the first run back so the later ones finish before it.
                release_first.wait(timeout=5)
            else:
                release_first.set()
            return f"<!-- page 1 -->\nrun {width}\n<!-- page 2 -->\nmore {width}", False

        seen = []
        with patch.object(gemini, "_transcribe", side_effect=transcribe):
            result = gemini.extract_document(a_pdf(14), PDF, "long.pdf", lambda done, total, waiting: seen.append((done, total)))

        marks = [int(m) for m in gemini._PAGE_MARK.findall(result["markdown"])]
        self.assertEqual(marks, [1, 2, 7, 8, 13, 14])
        self.assertLess(result["markdown"].index("run 100"), result["markdown"].index("run 106"))
        self.assertLess(result["markdown"].index("run 106"), result["markdown"].index("run 112"))
        self.assertEqual(result["pages"], 14)
        self.assertFalse(result["partial"])
        self.assertEqual(seen[0], (0, 14))
        self.assertEqual(seen[-1], (14, 14))

    def test_a_run_without_markers_gets_its_first_page(self):
        with patch.object(gemini, "_transcribe", return_value=("just text", False)):
            result = gemini.extract_document(a_pdf(8), PDF, "long.pdf")
        self.assertEqual([int(m) for m in gemini._PAGE_MARK.findall(result["markdown"])], [1, 7])

    def test_a_run_that_will_not_end_is_read_again_a_page_at_a_time(self):
        budgets = []
        lock = threading.Lock()

        def transcribe(_client, part, max_output_tokens=None):
            reader_pages = len(PdfReader(io.BytesIO(part.inline_data.data)).pages)
            width = first_width(part.inline_data.data)
            with lock:
                budgets.append((reader_pages, max_output_tokens))
            if reader_pages > 1 and width == 100:
                return "<!-- page 1 -->\nA" + "loop " * 500, True  # pages 1-6 ran away
            if reader_pages == 1 and width == 102:
                return "<!-- page 1 -->\nstart " + "loop " * 500, True  # page 3 is the culprit
            return f"<!-- page 1 -->\npage of width {width}", False

        with patch.object(gemini, "_transcribe", side_effect=transcribe):
            result = gemini.extract_document(a_pdf(8), PDF, "long.pdf")

        marks = [int(m) for m in gemini._PAGE_MARK.findall(result["markdown"])]
        self.assertEqual(marks, [1, 2, 3, 4, 5, 6, 7])
        # Only the page that would not end is cut short, and its loop is gone.
        self.assertTrue(result["partial"])
        self.assertIn("page of width 101", result["markdown"])
        self.assertIn("start loop", result["markdown"])
        self.assertLess(result["markdown"].count("loop"), 5)
        # No call is allowed to write without limit.
        self.assertIn((6, gemini.TOKENS_PER_PAGE * 6), budgets)
        self.assertIn((1, gemini.TOKENS_ONE_PAGE), budgets)

    def test_a_reply_stuck_in_a_loop_is_cut_where_it_starts(self):
        text = "Real content.\n" + "| a | b |\n" * 40
        self.assertEqual(gemini._trim_runaway(text), "Real content.\n| a | b |")
        self.assertEqual(gemini._trim_runaway("Nothing repeats here."), "Nothing repeats here.")

    def test_a_busy_api_is_tried_again(self):
        calls = []
        lock = threading.Lock()

        def transcribe(_client, _part, _budget=None):
            with lock:
                calls.append(1)
                if len(calls) == 1:
                    raise busy()
            return "<!-- page 1 -->\nA", False

        seen = []
        with patch.object(gemini, "_transcribe", side_effect=transcribe):
            result = gemini.extract_document(
                a_pdf(8), PDF, "long.pdf", lambda done, total, waiting: seen.append(waiting)
            )
        self.assertEqual(len(calls), 3)
        self.assertEqual(result["pages"], 8)
        # The student is told the read slowed down, then that it carried on.
        self.assertIn(True, seen)
        self.assertFalse(seen[-1])

    def test_a_refusal_slows_everyone_down_then_lets_them_back(self):
        throttle = gemini._throttle
        stop = threading.Event()
        throttle.acquire(stop)
        self.assertGreater(throttle.release(refused=True), 0)
        self.assertEqual(throttle._limit, gemini.EXTRACT_PARALLEL // 2)
        for _ in range(gemini.EXTRACT_PARALLEL * 4):
            throttle.acquire(stop)
            throttle.release(refused=False)
        self.assertEqual(throttle._limit, gemini.EXTRACT_PARALLEL)

    def test_an_api_that_stays_busy_fails_the_read_once_patience_runs_out(self):
        with (
            patch.object(gemini, "EXTRACT_PATIENCE_SECONDS", 0.1),
            patch.object(gemini, "_transcribe", side_effect=busy()),
        ):
            with self.assertRaises(gemini.GeminiError) as raised:
                gemini.extract_document(a_pdf(8), PDF, "long.pdf")
        self.assertEqual(raised.exception.status, 429)

    def test_another_kind_of_failure_is_not_retried(self):
        with patch.object(gemini, "_transcribe", side_effect=ValueError("broken")) as call:
            with self.assertRaises(gemini.GeminiError):
                gemini.extract_document(a_pdf(8), PDF, "long.pdf")
        self.assertLessEqual(call.call_count, 2)

    def test_a_large_pdf_is_read_in_runs_on_vertex(self):
        data = a_pdf(8)
        with (
            patch.object(gemini, "INLINE_MAX_BYTES", len(data) - 1),
            patch.object(gemini, "uses_vertex", return_value=True),
            patch.object(gemini, "_transcribe", return_value=("<!-- page 1 -->\nA", False)) as call,
        ):
            result = gemini.extract_document(data, PDF, "big.pdf")
        self.assertGreater(call.call_count, 1)
        self.assertEqual(result["pages"], 8)

    def test_a_large_image_is_still_refused_on_vertex(self):
        with (
            patch.object(gemini, "INLINE_MAX_BYTES", 4),
            patch.object(gemini, "uses_vertex", return_value=True),
        ):
            with self.assertRaises(gemini.GeminiError) as raised:
                gemini.extract_document(b"12345", "image/png", "scan.png")
        self.assertEqual(raised.exception.status, 413)


class EmbeddingBatchTests(unittest.TestCase):
    def test_batches_stay_in_budget_and_keep_order(self):
        sizes = []

        def embed_content(*, model, contents, config):
            sizes.append((len(contents), sum(len(t) for t in contents)))
            return MagicMock(embeddings=[MagicMock(values=[float(len(t))]) for t in contents])

        client = MagicMock()
        client.models.embed_content.side_effect = embed_content
        texts = ["x" * (1000 + i) for i in range(70)]
        with patch.object(gemini, "_client", return_value=client):
            vectors = gemini.embed_texts(texts)

        self.assertEqual([v[0] for v in vectors], [float(len(t)) for t in texts])
        self.assertGreater(len(sizes), 1)
        for count, chars in sizes:
            self.assertLessEqual(count, gemini.EMBED_BATCH)
            self.assertLessEqual(chars, gemini.EMBED_BATCH_CHARS)

    def test_one_oversized_text_still_goes_alone(self):
        client = MagicMock()
        client.models.embed_content.side_effect = lambda *, model, contents, config: MagicMock(
            embeddings=[MagicMock(values=[1.0]) for _ in contents]
        )
        with patch.object(gemini, "_client", return_value=client):
            vectors = gemini.embed_texts(["x" * (gemini.EMBED_BATCH_CHARS + 1), "y"])
        self.assertEqual(len(vectors), 2)


    def test_a_busy_api_is_waited_out(self):
        calls = []

        def embed_content(*, model, contents, config):
            calls.append(1)
            if len(calls) == 1:
                raise busy()
            return MagicMock(embeddings=[MagicMock(values=[1.0]) for _ in contents])

        client = MagicMock()
        client.models.embed_content.side_effect = embed_content
        with patch.object(gemini, "_client", return_value=client), patch.object(gemini, "EMBED_RETRY_WAITS", (0, 0)):
            self.assertEqual(len(gemini.embed_texts(["a", "b"])), 2)
        self.assertEqual(len(calls), 2)


def a_deck(tag: str) -> dict:
    return {
        "mcq": [{"q": f"Question {tag}", "o": ["a", "b", "c", "d"], "a": 0, "ex": "", "week": 1}, {"q": "Shared question?", "o": ["a", "b", "c", "d"], "a": 0, "ex": "", "week": 1}],
        "fc": [{"q": f"Card {tag}", "a": "", "week": 1}],
        "sa": [{"q": f"Problem {tag}", "keys": [], "model": "", "week": 1}],
        "topics": [f"Topic {tag} {i}" for i in range(6)],
        "topic_weeks": [1] * 6,
    }


@patch.object(gemini, "_client", MagicMock())
@patch.object(gemini, "SYNTH_RETRY_WAITS", (0, 0))
class LongDeckTests(unittest.TestCase):
    def text(self, pages: int) -> str:
        return "\n".join(f"<!-- page {n} -->\n" + f"content of page {n} " * 200 for n in range(1, pages + 1))

    def test_a_short_document_is_one_deck(self):
        with patch.object(gemini, "_synthesise_section", return_value=a_deck("x")) as call:
            deck = gemini.synthesise_deck("short text " * 50)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(len(deck["topics"]), 6)

    def test_a_long_document_gets_a_deck_for_each_section(self):
        text = self.text(40)
        self.assertGreater(len(text), gemini.SYNTH_MAX_CHARS * 2)
        sections = []
        lock = threading.Lock()

        def section(_client, _instructions, part):
            with lock:
                sections.append(part)
                return a_deck(str(len(sections)))

        with patch.object(gemini, "_synthesise_section", side_effect=section):
            deck = gemini.synthesise_deck(text)

        self.assertEqual(len(sections), 3)
        # Every page is in exactly one section, and sections start at a page.
        self.assertEqual(sum(len(gemini._PAGE_MARK.findall(s)) for s in sections), 40)
        self.assertTrue(all(s.startswith("<!-- page") for s in sections))
        self.assertEqual(len([q for q in deck["mcq"] if q["q"].startswith("Question")]), 3)
        # The same question from two sections is kept once.
        self.assertEqual(len([q for q in deck["mcq"] if q["q"] == "Shared question?"]), 1)
        self.assertEqual(len(deck["topics"]), 3 * gemini.SYNTH_TOPICS_PER_PART)
        self.assertEqual(len(deck["topics"]), len(deck["topic_weeks"]))
        self.assertEqual(deck["difficulty"], gemini.DEFAULT_DIFFICULTY)

    def test_a_very_long_document_stops_at_the_most_sections(self):
        with patch.object(gemini, "_synthesise_section", return_value=a_deck("x")) as call:
            gemini.synthesise_deck(self.text(200))
        self.assertEqual(call.call_count, gemini.SYNTH_MAX_PARTS)

    def test_one_failed_section_does_not_lose_the_rest(self):
        calls = []
        lock = threading.Lock()

        def section(_client, _instructions, _part):
            with lock:
                calls.append(1)
                first = len(calls) == 1
            if first:
                raise gemini.GeminiError("broken", 502)
            return a_deck(str(len(calls)))

        with patch.object(gemini, "_synthesise_section", side_effect=section):
            deck = gemini.synthesise_deck(self.text(40))
        self.assertEqual(len([q for q in deck["mcq"] if q["q"].startswith("Question")]), 2)

    def test_every_section_failing_fails_the_deck(self):
        with patch.object(gemini, "_synthesise_section", side_effect=gemini.GeminiError("busy", 429)):
            with self.assertRaises(gemini.GeminiError):
                gemini.synthesise_deck(self.text(40))


PLAN = [
    {"teaching_week": 1, "lecture_topic": "Vectors", "tutorial_topic": None},
    {"teaching_week": 2, "lecture_topic": "Gauss's law", "tutorial_topic": None},
    {"teaching_week": 3, "lecture_topic": "Potential", "tutorial_topic": None},
]


def spans(*runs):
    return [gemini.WeekSpan(week=w, first_page=a, last_page=b) for w, a, b in runs]


class WeekMapTests(unittest.TestCase):
    def test_runs_are_made_to_cover_every_page_end_to_end(self):
        pages = list(range(1, 21))
        tidy = gemini._tidy_spans(spans((1, 2, 6), (2, 9, 15), (3, 15, 30)), pages, {1, 2, 3})
        self.assertEqual(tidy, [{"week": 1, "first": 1, "last": 8}, {"week": 2, "first": 9, "last": 14}, {"week": 3, "first": 15, "last": 20}])

    def test_weeks_not_in_the_plan_and_admin_pages_join_a_neighbour(self):
        pages = list(range(1, 11))
        tidy = gemini._tidy_spans(spans((None, 1, 2), (1, 3, 5), (9, 6, 7), (2, 8, 10)), pages, {1, 2, 3})
        self.assertEqual(tidy, [{"week": 1, "first": 1, "last": 7}, {"week": 2, "first": 8, "last": 10}])

    def test_nothing_to_match_without_a_plan_or_pages(self):
        self.assertEqual(gemini.map_pages_to_weeks("<!-- page 1 -->\na\n<!-- page 2 -->\nb", []), [])
        self.assertEqual(gemini.map_pages_to_weeks("no page markers", PLAN), [])


@patch.object(gemini, "_client", MagicMock())
@patch.object(gemini, "SYNTH_RETRY_WAITS", (0, 0))
class DeckByWeekTests(unittest.TestCase):
    def notes(self) -> str:
        return "\n".join(f"<!-- page {n} -->\nweek material on page {n} " + "x" * 3000 for n in range(1, 31))

    def test_each_week_gets_questions_from_its_own_pages_tagged_with_it(self):
        mapped = [{"week": 1, "first": 1, "last": 10}, {"week": 2, "first": 11, "last": 22}, {"week": 3, "first": 23, "last": 30}]
        seen = []
        lock = threading.Lock()

        def section(_client, instructions, part):
            pages = [int(n) for n in gemini._PAGE_MARK.findall(part)]
            with lock:
                seen.append((pages[0], pages[-1], instructions[-1]))
            deck = a_deck(f"p{pages[0]}")
            for key in ("mcq", "fc", "sa"):
                for item in deck[key]:
                    item["week"] = 13  # the model's guess, overruled
            return deck

        with (
            patch.object(gemini, "map_pages_to_weeks", return_value=mapped),
            patch.object(gemini, "_synthesise_section", side_effect=section),
        ):
            deck = gemini.synthesise_deck(self.notes(), weeks=PLAN, week_from=1, week_to=3)

        # Sections never straddle two weeks.
        for first, last, _ in seen:
            self.assertEqual({w for w in (1, 2, 3) if mapped[w - 1]["first"] <= first <= mapped[w - 1]["last"]},
                             {w for w in (1, 2, 3) if mapped[w - 1]["first"] <= last <= mapped[w - 1]["last"]})
        weeks_asked = {q["week"] for q in deck["mcq"] if q["q"].startswith("Question")}
        self.assertEqual(weeks_asked, {1, 2, 3})
        self.assertEqual(set(deck["topic_weeks"]), {1, 2, 3})
        self.assertEqual(deck["week_spans"], mapped)
        # Each section is told which week it is.
        self.assertTrue(all("week" in brief.lower() for *_, brief in seen))

    def test_one_weeks_material_is_not_matched(self):
        with (
            patch.object(gemini, "map_pages_to_weeks") as mapping,
            patch.object(gemini, "_synthesise_section", return_value=a_deck("x")),
        ):
            gemini.synthesise_deck(self.notes()[:20000], weeks=PLAN, week_from=2)
        mapping.assert_not_called()

    def test_notes_that_cannot_be_matched_are_cut_by_length(self):
        with (
            patch.object(gemini, "map_pages_to_weeks", side_effect=gemini.GeminiError("busy", 429)),
            patch.object(gemini, "_synthesise_section", return_value=a_deck("x")) as call,
        ):
            deck = gemini.synthesise_deck(self.notes(), weeks=PLAN, week_from=1, week_to=3)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(deck["week_spans"], [])

    def test_many_weeks_of_long_notes_stay_within_the_most_sections(self):
        self.assertLessEqual(sum(gemini._sections_per_week([200_000] * 4)), gemini.SYNTH_MAX_WEEK_PARTS)
        self.assertEqual(gemini._sections_per_week([1000] * 10), [1] * 10)


class ProgressTests(unittest.TestCase):
    def tearDown(self):
        ingestion_jobs.clear_progress("i1")

    def test_a_running_job_shows_how_far_it_has_got(self):
        ingestion_jobs.set_progress("i1", "Reading pages: 12 of 60")
        shaped = ingestion_jobs.shape({"ingestion_id": "i1", "filename": "a.pdf", "status": "extracting"})
        self.assertEqual(shaped["message"], "Reading pages: 12 of 60")

    def test_a_finished_job_does_not(self):
        ingestion_jobs.set_progress("i1", "Reading pages: 12 of 60")
        shaped = ingestion_jobs.shape({"ingestion_id": "i1", "filename": "a.pdf", "status": "done", "result": {}})
        self.assertEqual(shaped["message"], "Done.")

    def test_a_long_read_keeps_the_row_fresh(self):
        with patch.object(ingestion_jobs, "update") as update:
            ingestion_jobs.set_progress("i1", "Reading pages: 6 of 60")
            update.assert_not_called()
            ingestion_jobs._touched["i1"] -= ingestion_jobs.TOUCH_EVERY
            ingestion_jobs.set_progress("i1", "Reading pages: 12 of 60")
            update.assert_called_once()


if __name__ == "__main__":
    unittest.main()
