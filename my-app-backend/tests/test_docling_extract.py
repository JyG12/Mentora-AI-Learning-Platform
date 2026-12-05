"""The page-marker contract between docling_extract and chunking.

These run without docling installed -- which is the point, since docling is an
optional dependency (requirements-docling.txt) and CI does not have it.
_render_pages only touches `doc.pages` and `doc.export_to_markdown(page_no=)`,
so a stub stands in for a DoclingDocument.
"""

# Python 3.9 evaluates annotations eagerly, and the venv here is 3.9; the two
# modules under test already do this for the same reason.
from __future__ import annotations

import unittest

import docling_extract
from chunking import markdown_to_payload

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


class FakeDoc:
    """Enough of a DoclingDocument for _render_pages. `fail_on` raises."""

    def __init__(self, pages: dict[int, str], fail_on: set[int] | None = None):
        self.pages = pages
        self._fail_on = fail_on or set()

    def export_to_markdown(self, page_no=None, **_kwargs):
        if page_no is None:
            return "\n\n".join(self.pages[n] for n in sorted(self.pages))
        if page_no in self._fail_on:
            raise RuntimeError(f"page {page_no} is broken")
        return self.pages[page_no]


def page_numbers(markdown: str) -> list[int]:
    return [p["page_number"] for p in markdown_to_payload(markdown)["pages"]]


class RenderPagesTests(unittest.TestCase):
    def test_marker_before_every_page(self):
        markdown, failed = docling_extract._render_pages(
            FakeDoc({1: "# Kinematics", 2: "# Dynamics", 3: "# Energy"})
        )
        self.assertFalse(failed)
        self.assertTrue(markdown.startswith("<!-- page 1 -->\n# Kinematics"))
        self.assertEqual(page_numbers(markdown), [1, 2, 3])

    def test_document_without_pages_is_one_page(self):
        # Word has no page model in docling; it must still carry a marker.
        markdown, failed = docling_extract._render_pages(FakeDoc({}))
        self.assertFalse(failed)
        self.assertEqual(page_numbers(markdown), [1])

    def test_failed_page_is_partial_and_keeps_the_rest(self):
        markdown, failed = docling_extract._render_pages(
            FakeDoc({1: "# Kinematics", 2: "# Dynamics", 3: "# Energy"}, fail_on={2})
        )
        self.assertTrue(failed)
        # The marker survives, so pages after the failure keep their numbers.
        self.assertEqual(page_numbers(markdown), [1, 2, 3])
        self.assertIn("# Kinematics", markdown)
        self.assertIn("# Energy", markdown)
        self.assertNotIn("# Dynamics", markdown)

    def test_pages_are_ordered_numerically(self):
        markdown, _ = docling_extract._render_pages(FakeDoc({10: "ten", 2: "two", 1: "one"}))
        self.assertEqual(page_numbers(markdown), [1, 2, 10])


class DisplayMathTests(unittest.TestCase):
    def test_lone_formula_line_becomes_a_block(self):
        self.assertEqual(
            docling_extract._promote_display_math("text\n$$E = mc^2$$\nmore"),
            "text\n$$\nE = mc^2\n$$\nmore",
        )

    def test_inline_math_is_left_alone(self):
        markdown = "the mass $m$ and $$E$$ inline"
        self.assertEqual(docling_extract._promote_display_math(markdown), markdown)


class RoutingTests(unittest.TestCase):
    def test_handles_office_formats_only(self):
        self.assertTrue(docling_extract.handles(DOCX))
        self.assertTrue(docling_extract.handles(PPTX))
        # PDFs, images and text are Gemini's job.
        self.assertFalse(docling_extract.handles("application/pdf"))
        self.assertFalse(docling_extract.handles("text/markdown"))

    def test_stream_name_gets_an_extension_docling_can_sniff(self):
        self.assertEqual(docling_extract._stream_name("notes", DOCX), "notes.docx")
        self.assertEqual(docling_extract._stream_name("notes.docx", DOCX), "notes.docx")
        self.assertEqual(docling_extract._stream_name("", DOCX), "upload.docx")

    def test_legacy_advice_is_only_for_legacy_formats(self):
        self.assertIn(".docx", docling_extract.legacy_advice("application/msword") or "")
        self.assertIsNone(docling_extract.legacy_advice(DOCX))
        self.assertIsNone(docling_extract.legacy_advice("application/pdf"))

    def test_legacy_office_formats_are_refused_with_advice(self):
        with self.assertRaises(docling_extract.DoclingError) as caught:
            docling_extract.extract_document(b"x", "application/msword", "old.doc")
        self.assertEqual(caught.exception.status, 415)
        self.assertIn(".docx", str(caught.exception))

    @unittest.skipIf(docling_extract.is_available(), "docling is installed here")
    def test_without_docling_it_says_so_rather_than_crashing(self):
        # The Render deployment: the module imports, but cannot extract.
        with self.assertRaises(docling_extract.DoclingUnavailable):
            docling_extract.extract_document(b"x", DOCX, "a.docx")


if __name__ == "__main__":
    unittest.main()
