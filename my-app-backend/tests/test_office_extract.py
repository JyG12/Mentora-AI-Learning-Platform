"""The light office reader, and the page-marker contract it shares with chunking.

These need no optional extras: python-docx, python-pptx and openpyxl are in
requirements.txt, which is the point of this module existing beside
docling_extract.
"""

from __future__ import annotations

import io
import unittest

import office_extract
from chunking import markdown_to_payload

DOCX = office_extract.WORD
PPTX = office_extract.POWERPOINT
XLSX = office_extract.EXCEL


def a_word_file(**kwargs) -> bytes:
    from docx import Document

    d = Document()
    d.add_heading(kwargs.get("title", "A Lecture"), 0)
    d.add_heading("First section", level=1)
    d.add_paragraph("Some body text.")
    if kwargs.get("table"):
        t = d.add_table(rows=2, cols=2)
        for r, row in enumerate([["Index", "Meaning"], ["Cp", "spread | only"]]):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def a_deck(slides: int = 3) -> bytes:
    from pptx import Presentation

    p = Presentation()
    for i in range(slides):
        s = p.slides.add_slide(p.slide_layouts[1])
        s.shapes.title.text = f"Slide {i + 1}"
        s.placeholders[1].text = f"Point {i + 1}"
    buf = io.BytesIO()
    p.save(buf)
    return buf.getvalue()


def a_workbook(sheets: int = 2) -> bytes:
    from openpyxl import Workbook

    w = Workbook()
    w.active.title = "First"
    w.active.append(["Component", "Weight"])
    w.active.append(["Quiz", "10%"])
    for i in range(1, sheets):
        s = w.create_sheet(f"Sheet{i}")
        s.append(["a", "b"])
    buf = io.BytesIO()
    w.save(buf)
    return buf.getvalue()


class RoutingTests(unittest.TestCase):
    def test_handles_office_formats_only(self):
        self.assertTrue(office_extract.handles(DOCX))
        self.assertTrue(office_extract.handles(XLSX))
        self.assertFalse(office_extract.handles("application/pdf"))

    def test_legacy_formats_are_refused_with_advice(self):
        with self.assertRaises(office_extract.OfficeError) as caught:
            office_extract.extract_document(b"x", "application/msword", "old.doc")
        self.assertEqual(caught.exception.status, 415)
        self.assertIn(".docx", str(caught.exception))

    def test_an_empty_file_is_rejected(self):
        with self.assertRaises(office_extract.OfficeError) as caught:
            office_extract.extract_document(b"", DOCX, "empty.docx")
        self.assertEqual(caught.exception.status, 400)

    def test_an_unreadable_file_is_422_not_500(self):
        with self.assertRaises(office_extract.OfficeError) as caught:
            office_extract.extract_document(b"not a zip at all", DOCX, "broken.docx")
        self.assertEqual(caught.exception.status, 422)


class WordTests(unittest.TestCase):
    def test_headings_sit_below_the_title(self):
        md = office_extract.extract_document(a_word_file(), DOCX, "a.docx")["markdown"]
        self.assertIn("# A Lecture", md)
        # Title is the document's h1, so Heading 1 must not collide with it.
        self.assertIn("## First section", md)

    def test_word_is_a_single_page(self):
        result = office_extract.extract_document(a_word_file(), DOCX, "a.docx")
        self.assertEqual(result["pages"], 1)
        self.assertTrue(result["markdown"].startswith("<!-- page 1 -->"))

    def test_a_table_becomes_a_markdown_table_with_pipes_escaped(self):
        md = office_extract.extract_document(a_word_file(table=True), DOCX, "a.docx")["markdown"]
        self.assertIn("| Index | Meaning |", md)
        self.assertIn("| --- | --- |", md)
        # A pipe inside a cell would otherwise end the column early.
        self.assertIn(r"spread \| only", md)


class SlideAndSheetTests(unittest.TestCase):
    def test_one_page_per_slide(self):
        result = office_extract.extract_document(a_deck(3), PPTX, "d.pptx")
        self.assertEqual(result["pages"], 3)
        for n in (1, 2, 3):
            self.assertIn(f"<!-- page {n} -->", result["markdown"])

    def test_one_page_per_worksheet(self):
        result = office_extract.extract_document(a_workbook(2), XLSX, "w.xlsx")
        self.assertEqual(result["pages"], 2)
        self.assertIn("## First", result["markdown"])

    def test_a_sheet_is_not_padded_out_to_the_column_cap(self):
        md = office_extract.extract_document(a_workbook(1), XLSX, "w.xlsx")["markdown"]
        header = next(line for line in md.splitlines() if line.startswith("| Component"))
        # Two columns of data must not come back as MAX_SHEET_COLS of them.
        self.assertEqual(header.count("|"), 3, header)


class ChunkingContractTests(unittest.TestCase):
    """The markers are only useful if chunking reads them back."""

    def test_chunking_recovers_every_page_number(self):
        for data, mime, expected in [
            (a_word_file(), DOCX, [1]),
            (a_deck(3), PPTX, [1, 2, 3]),
            (a_workbook(2), XLSX, [1, 2]),
        ]:
            md = office_extract.extract_document(data, mime, "f")["markdown"]
            pages = [p["page_number"] for p in markdown_to_payload(md)["pages"]]
            self.assertEqual(pages, expected, mime)

    def test_the_result_matches_the_other_extractors(self):
        result = office_extract.extract_document(a_deck(1), PPTX, "d.pptx")
        self.assertEqual(
            sorted(result), ["filename", "formulas", "markdown", "pages", "partial"]
        )
        self.assertFalse(result["partial"])
        # Nothing here reads a formula out of a picture; the key is present so
        # callers need not know which extractor ran.
        self.assertEqual(result["formulas"]["found"], 0)


if __name__ == "__main__":
    unittest.main()
