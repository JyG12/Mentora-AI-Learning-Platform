"""Office documents -> markdown, without the machine learning.

The same contract as gemini.extract_document and docling_extract.extract_document:

    extract_document(data, mime_type, filename)
        -> {"filename", "markdown", "pages", "partial", "formulas"}

**Why this exists alongside docling_extract.** docling is a layout model: it
looks at a rendered page and works out where the text is. That is the right
tool for a scanned PDF and the wrong one for a .docx, because an Office file
is a zip of XML that already says what every paragraph, cell and slide
contains. Reading that XML is both lighter and more faithful than inferring it
from pixels.

The practical difference is the deployment. docling pulls in PyTorch, several
gigabytes, which does not fit Render's free plan, so office uploads fail in
production. python-docx, python-pptx and openpyxl total about 46MB and run
anywhere, so this reads office documents on the deployed app.

routes/upload.py prefers docling when it is installed and falls back to this,
so a machine with the extras keeps docling's richer table handling and
everything else still works.

What this does not do, and docling does: recognise formulas from images (an
equation saved as a picture stays a picture), and read a PDF. PDFs are
Gemini's job here anyway.

Page markers, which chunking.markdown_to_payload splits on to keep page
numbers on the chunks indexed for Protege:

  * PowerPoint: one page per slide, which is what a slide is.
  * Excel: one page per worksheet.
  * Word: a single page 1. Word has no page model in the file; pagination is
    decided by whatever renders it. docling behaves the same way.
"""

from __future__ import annotations

import io
import logging
import re

log = logging.getLogger(__name__)

try:
    import docx  # python-docx
    import openpyxl
    from pptx import Presentation

    _IMPORT_ERROR: str | None = None
except ImportError as err:  # pragma: no cover - the dependency is in requirements.txt
    _IMPORT_ERROR = str(err)

# Shared with docling_extract so the route has one source of truth for which
# mime types are office documents and which are the unreadable legacy ones.
from docling_extract import LEGACY_MIME_TYPES, MIME_TYPES, legacy_advice  # noqa: E402,F401

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
POWERPOINT = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# A sheet wider or longer than this is a data dump, not course material; the
# rest is dropped rather than flooding the index with numbers.
MAX_SHEET_ROWS = 200
MAX_SHEET_COLS = 30

_PAGE_MARKER = "<!-- page {n} -->"
_PAGE_FAILED = "*[This page could not be read.]*"


class OfficeUnavailable(RuntimeError):
    """The office readers are not installed."""


class OfficeError(RuntimeError):
    """The document could not be read. `status` is the HTTP status to relay."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def is_available() -> bool:
    return _IMPORT_ERROR is None


def handles(mime_type: str) -> bool:
    return mime_type in MIME_TYPES


# -- markdown helpers ------------------------------------------------------


def _clean(text: str) -> str:
    """Collapse the runs of whitespace Office files are full of."""
    return re.sub(r"[ \t ]+", " ", (text or "").replace("\r", "\n")).strip()


def _table_markdown(rows: list[list[str]]) -> str:
    """Rows -> a GitHub markdown table. The first row is the header.

    Pipes inside a cell would end the column early, so they are escaped.
    """
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    padded = [[_clean(c).replace("|", "\\|") or " " for c in r] + [" "] * (width - len(r)) for r in rows]
    header, *body = padded
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * width) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(out)


# -- per format ------------------------------------------------------------


def _read_word(data: bytes) -> tuple[list[str], bool]:
    """A .docx as one page. Headings keep their level; tables become tables."""
    document = docx.Document(io.BytesIO(data))
    parts: list[str] = []

    # body.iterchildren keeps paragraphs and tables in document order, which
    # zipping the two collections separately would lose.
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in document.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            text = _clean(paragraph.text)
            if not text:
                continue
            style = (paragraph.style.name or "") if paragraph.style is not None else ""
            match = re.match(r"Heading (\d)", style)
            if match:
                # Title is the document's h1, so Heading 1 sits below it at h2.
                parts.append("#" * min(int(match.group(1)) + 1, 6) + " " + text)
            elif style == "Title":
                parts.append("# " + text)
            elif style.startswith("List"):
                parts.append("- " + text)
            else:
                parts.append(text)
        elif tag == "tbl":
            table = Table(child, document)
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            markdown = _table_markdown(rows)
            if markdown:
                parts.append(markdown)

    return ["\n\n".join(parts)], False


def _read_powerpoint(data: bytes) -> tuple[list[str], bool]:
    """One page per slide, with the slide's title as a heading."""
    presentation = Presentation(io.BytesIO(data))
    pages: list[str] = []
    failed = False

    for index, slide in enumerate(presentation.slides, start=1):
        try:
            title = ""
            if slide.shapes.title is not None:
                title = _clean(slide.shapes.title.text)
            body: list[str] = []
            for shape in slide.shapes:
                if shape == slide.shapes.title:
                    continue
                if shape.has_table:
                    rows = [[c.text for c in r.cells] for r in shape.table.rows]
                    body.append(_table_markdown(rows))
                    continue
                if not getattr(shape, "has_text_frame", False):
                    continue
                for paragraph in shape.text_frame.paragraphs:
                    text = _clean("".join(run.text for run in paragraph.runs))
                    if text:
                        # Indent level is the bullet depth PowerPoint stores.
                        body.append("  " * (paragraph.level or 0) + "- " + text)
            notes = ""
            if slide.has_notes_slide:
                notes = _clean(slide.notes_slide.notes_text_frame.text)
            section = [f"## {title}" if title else f"## Slide {index}"]
            section += [b for b in body if b]
            if notes:
                section.append(f"*Speaker notes: {notes}*")
            pages.append("\n\n".join(section))
        except Exception:  # noqa: BLE001 - one bad slide must not lose the deck
            log.exception("could not read slide %s", index)
            failed = True
            pages.append(_PAGE_FAILED)

    return pages, failed


def _read_excel(data: bytes) -> tuple[list[str], bool]:
    """One page per worksheet, each as a markdown table."""
    # read_only streams the sheet instead of building the whole object model;
    # data_only gives the cached result of a formula rather than "=SUM(A1:A9)",
    # which is what a reader wants.
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    pages: list[str] = []
    failed = False
    try:
        for sheet in workbook.worksheets:
            try:
                rows: list[list[str]] = []
                for row in sheet.iter_rows(max_row=MAX_SHEET_ROWS, max_col=MAX_SHEET_COLS, values_only=True):
                    values = ["" if v is None else str(v) for v in row]
                    if any(v.strip() for v in values):
                        rows.append(values)
                # iter_rows pads every row out to max_col, and a read-only
                # sheet's own dimensions are often wrong, so the real width is
                # the last column that actually holds something.
                width = max((i + 1 for r in rows for i, v in enumerate(r) if v.strip()), default=0)
                rows = [r[:width] for r in rows]
                section = [f"## {sheet.title}"]
                if rows:
                    section.append(_table_markdown(rows))
                    if sheet.max_row and sheet.max_row > MAX_SHEET_ROWS:
                        section.append(f"*[{sheet.max_row - MAX_SHEET_ROWS} further rows not shown.]*")
                else:
                    section.append("*[This sheet is empty.]*")
                pages.append("\n\n".join(section))
            except Exception:  # noqa: BLE001
                log.exception("could not read sheet %r", sheet.title)
                failed = True
                pages.append(_PAGE_FAILED)
    finally:
        workbook.close()
    return pages, failed


_READERS = {WORD: _read_word, POWERPOINT: _read_powerpoint, EXCEL: _read_excel}


# -- the entry point -------------------------------------------------------


def extract_document(data: bytes, mime_type: str, filename: str) -> dict:
    """Office document bytes -> the same dict every extractor here returns.

    `formulas` is always zero: Office equations arrive as text or as a picture,
    and nothing here recognises a picture. The key is present so callers do not
    have to know which extractor ran.
    """
    advice = legacy_advice(mime_type)
    if advice:
        raise OfficeError(advice, 415)
    if not is_available():
        raise OfficeUnavailable(f"The office document readers are not installed: {_IMPORT_ERROR}")
    reader = _READERS.get(mime_type)
    if reader is None:
        raise OfficeError(f"{mime_type} is not an office document.", 415)
    if not data:
        raise OfficeError("That file is empty.", 400)

    try:
        pages, failed = reader(data)
    except OfficeError:
        raise
    except Exception as err:  # noqa: BLE001 - every reader failure is one error
        log.exception("could not read %s", filename)
        raise OfficeError("The document could not be read. Please try another file.", 422) from err

    sections = [
        f"{_PAGE_MARKER.format(n=number)}\n{(body or '').strip()}".strip()
        for number, body in enumerate(pages, start=1)
    ]
    markdown = "\n\n".join(sections).strip()
    if not re.sub(r"<!--.*?-->", "", markdown).strip():
        raise OfficeError("That document appears to be empty.", 422)

    return {
        "filename": filename,
        "markdown": markdown,
        "pages": max(len(pages), 1),
        "partial": failed,
        "formulas": {"found": 0, "filled": 0, "no_image": 0, "failed": 0},
    }
