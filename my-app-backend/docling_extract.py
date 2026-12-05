"""Docling extraction: office documents -> markdown, in process.

The counterpart to gemini.extract_document, with the same signature and the
same return shape, for the file types Gemini cannot read natively. Gemini
takes PDFs, images and text; Word, PowerPoint and Excel come here.

    extract_document(data, mime_type, filename)
        -> {"filename", "markdown", "pages", "partial", "formulas"}

This was the ai service's POST /extract. It runs inside the backend now, so an
upload is one process and one timeout instead of two.

**docling is an optional dependency.** It pulls in PyTorch, which does not fit
Render's free plan, so it lives in requirements-docling.txt and is not
installed in production. Everything here is written to survive its absence:
importing this module always works, `is_available()` reports whether it can
actually run, and extract_document raises DoclingUnavailable if asked to work
without it. Callers check is_available() first -- see routes/upload.py.

The markdown carries a `<!-- page N -->` line before each page, which is what
chunking.markdown_to_payload splits on to keep page numbers on the chunks
indexed for Protege. PowerPoint slides and Excel sheets are pages; Word has no
page model in docling, so a .docx comes back as a single page 1.
"""

from __future__ import annotations

import io
import logging
import os
import re
import threading

# Must be set before huggingface_hub is first imported (docling pulls it in).
# Without it, model downloads die on Windows with "WinError 1314: A required
# privilege is not held" -- the cache wants to create symlinks, which needs
# Developer Mode or an elevated shell. Disabling them makes the cache copy
# files instead. No effect on Linux, where the symlinks work.
if os.name == "nt":
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")

log = logging.getLogger(__name__)

try:
    from docling.datamodel.base_models import ConversionStatus, DocumentStream, InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc.document import DoclingDocument, FormulaItem

    _IMPORT_ERROR: str | None = None
except ImportError as err:  # docling not installed: the Render case
    _IMPORT_ERROR = str(err)


# What the upload route sends here rather than to Gemini. docling reads plenty
# more (HTML, CSV, images, PDF), but those are Gemini's job; this is the set
# Gemini has no native support for.
MIME_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
}

# Pre-2007 binary Office formats. docling cannot read these at all, and the
# error it gives for them is unhelpful, so we say what to do instead.
LEGACY_MIME_TYPES = {
    "application/msword": ".doc",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.ms-excel": ".xls",
}


class DoclingUnavailable(RuntimeError):
    """docling is not installed in this deployment."""


class DoclingError(RuntimeError):
    """Extraction failed. `status` is the HTTP status the route should relay."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def is_available() -> bool:
    """True if docling is installed and this module can extract."""
    return _IMPORT_ERROR is None


def handles(mime_type: str) -> bool:
    """True if `mime_type` is one the route should send here."""
    return mime_type in MIME_TYPES


def legacy_advice(mime_type: str) -> str | None:
    """Why a pre-2007 Office file cannot be read, and what to do instead.

    None for anything else. Whether a .doc can be read is a fact about the
    format, not about this deployment, so the route says this before it checks
    whether docling is installed -- otherwise the answer would be the unrelated
    "not supported on this server" and the student would never learn to
    re-save the file.
    """
    extension = LEGACY_MIME_TYPES.get(mime_type)
    if extension is None:
        return None
    return f"{extension} files are not supported. Save it as {extension}x and upload that instead."


# -- the converter --------------------------------------------------------
#
# Built once when the module is imported, never per request: a DocumentConverter
# holds the layout and OCR models, and rebuilding it per upload would reload
# them every time.
#
# Construction itself is cheap -- docling builds a format's pipeline lazily, on
# the first conversion of that format -- so importing this module does not
# block app startup. The model load (and, on a cold machine, the download) is
# paid by the first office upload instead.

_converter: DocumentConverter | None = None

# docling's models are not safe to drive from two threads at once, so
# conversions queue up behind this. Fine while uploads arrive one at a time;
# a real job queue is the fix when they do not. It also covers the ONNX
# sessions in mfr.py, which have the same constraint.
_convert_lock = threading.Lock()


def _build_converter() -> DocumentConverter:
    pipeline_options = PdfPipelineOptions(
        # docling's own formula enrichment is a VLM that costs ~100s per
        # formula on CPU. We let it locate formulas and read them with
        # pix2text-mfr instead, at ~2s each. See mfr.py.
        do_formula_enrichment=False,
        # _fill_formulas crops each formula out of the page raster, so the
        # rasters have to be kept. images_scale trades memory for the
        # resolution the recogniser needs on small subscripts.
        generate_page_images=True,
        images_scale=3.0,
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
    )


if is_available():
    _converter = _build_converter()


# -- page markers ---------------------------------------------------------

_PAGE_MARKER = "<!-- page {n} -->"

# Chunking reads page numbers off these markers, so a page we could not render
# still gets its marker: dropping it silently would shift the page numbers the
# chunks after it are indexed under.
_PAGE_FAILED = "*[This page could not be read.]*"


def _render_pages(doc: DoclingDocument) -> tuple[str, bool]:
    """The document as markdown, one `<!-- page N -->` section per page.

    Returns the markdown and whether any page failed. One bad page does not
    lose the rest of the document: it is marked and skipped, and the caller
    reports `partial: true`.
    """
    page_numbers = sorted(doc.pages) if doc.pages else []

    if not page_numbers:
        # Word has no page model in docling (only PowerPoint slides and Excel
        # sheets become pages), so a .docx is one page as far as chunking is
        # concerned. Still marked, so every extractor's markdown looks alike.
        return f"{_PAGE_MARKER.format(n=1)}\n{doc.export_to_markdown()}", False

    sections: list[str] = []
    failed = False
    for number in page_numbers:
        try:
            body = doc.export_to_markdown(page_no=number)
        except Exception:  # noqa: BLE001 - one bad page must not lose the rest
            log.exception("docling could not render page %s", number)
            failed = True
            body = _PAGE_FAILED
        sections.append(f"{_PAGE_MARKER.format(n=number)}\n{body.strip()}".strip())

    return "\n\n".join(sections), failed


# A line that is nothing but a `$$...$$` block.
_ONE_LINE_DISPLAY_MATH = re.compile(r"^[ \t]*\$\$(?P<latex>.+?)\$\$[ \t]*$", re.MULTILINE)


def _promote_display_math(markdown: str) -> str:
    """Rewrite `$$x$$` on its own line as a fenced `$$\\nx\\n$$` block.

    docling exports display formulas as a single line. The CommonMark maths
    extensions (remark-math, and everything built on micromark) read that as
    *inline* maths -- only the fenced, multi-line form becomes a display
    equation. The difference is visible: an inline formula sits in the run of
    text at body size instead of centred on its own line.

    Done here rather than in the frontend so the stored markdown is correct for
    any renderer that reads it later, not just ours.
    """
    return _ONE_LINE_DISPLAY_MATH.sub(lambda m: f"$$\n{m.group('latex').strip()}\n$$", markdown)


# -- formulas -------------------------------------------------------------
#
# docling's base pass finds every formula but leaves each one as an empty
# FormulaItem that markdown renders as `<!-- formula-not-decoded -->`. Reading
# them with docling's own enrichment costs ~100s each on CPU; cropping the
# region and running mfr.py over it costs ~2s. So we let docling do layout,
# text and tables, and fill the formulas in ourselves.
#
# This mostly idles on office uploads: cropping needs a page raster, which only
# the PDF pipeline produces, and Word's own equations already arrive decoded.
# It earns its place when docling takes a PDF -- the no-GEMINI_API_KEY path.


def _iter_undecoded_formulas(doc: DoclingDocument):
    """Yield the formulas docling located but could not read.

    `text` is what markdown export uses; when it is empty the export falls back
    to the not-decoded comment. `orig` holds the raw text layer, which is the
    mangled "Attention( Q,K,V ) = softmax( QK T d k )" version -- present, but
    not usable as LaTeX.
    """
    for item, _level in doc.iterate_items():
        if isinstance(item, FormulaItem) and not (item.text or "").strip():
            yield item


def _fill_formulas(doc: DoclingDocument) -> dict[str, int]:
    """Recognise every undecoded formula in `doc`, in place.

    Returns counts for logging. A formula the recogniser cannot read is left
    undecoded rather than filled with garbage: a visible "not decoded" marker
    is more honest to a student than a confidently wrong equation.
    """
    stats = {"found": 0, "filled": 0, "no_image": 0, "failed": 0}

    items = list(_iter_undecoded_formulas(doc))
    if not items:
        return stats

    # Imported here, not at module scope, so the recogniser's model is only
    # downloaded and loaded when a document actually contains a formula.
    from mfr import recognize_formula, sanitize_latex

    for item in items:
        stats["found"] += 1

        # Needs pipeline_options.generate_page_images=True, otherwise there is
        # no page raster to crop from and this quietly returns None.
        image = item.get_image(doc)
        if image is None:
            stats["no_image"] += 1
            continue

        try:
            latex = sanitize_latex(recognize_formula(image))
        except Exception:  # noqa: BLE001 - one unreadable formula is not fatal
            stats["failed"] += 1
            log.exception("formula recognition failed for %s", item.self_ref)
            continue

        if not latex:
            stats["failed"] += 1
            continue

        # Setting `text` is what makes markdown export emit $$...$$ instead of
        # the not-decoded comment.
        item.text = latex
        stats["filled"] += 1

    return stats


# -- the entry point ------------------------------------------------------


def _stream_name(filename: str, mime_type: str) -> str:
    """A name docling can sniff the format from.

    docling picks the backend off the extension, so a file the browser sent as
    "notes" with a Word mime type needs the suffix putting back.
    """
    extension = MIME_TYPES.get(mime_type, "")
    if not filename:
        return f"upload{extension}"
    if extension and not filename.lower().endswith(extension):
        return f"{filename}{extension}"
    return filename


def extract_document(data: bytes, mime_type: str, filename: str) -> dict:
    """Document bytes -> {"filename", "markdown", "pages", "partial", "formulas"}.

    The same contract as gemini.extract_document, plus `formulas`: counts of
    what the formula recogniser found and filled.

    Slow and synchronous -- docling runs its layout models on the CPU, and the
    first call also loads them. The caller owns the timeout budget.

    Raises DoclingUnavailable if docling is not installed, and DoclingError
    (carrying a `status` to relay) if the document cannot be read.
    """
    # Checked before is_available(): whether a .doc can be read is a fact about
    # the format, not about this deployment, so the advice holds either way.
    advice = legacy_advice(mime_type)
    if advice:
        raise DoclingError(advice, 415)
    if not is_available():
        raise DoclingUnavailable(
            "Office documents need the optional docling extras "
            f"(pip install -r requirements-docling.txt): {_IMPORT_ERROR}"
        )
    if not data:
        raise DoclingError("That file is empty.", 400)

    # Convert from memory: the upload is never written to disk.
    source = DocumentStream(name=_stream_name(filename, mime_type), stream=io.BytesIO(data))
    try:
        with _convert_lock:
            result = _converter.convert(source)
    except Exception as err:  # noqa: BLE001 - every docling failure is one error
        log.exception("docling conversion failed for %s", filename)
        raise DoclingError("The document could not be read. Please try another file.", 422) from err

    if result.status == ConversionStatus.FAILURE:
        log.error("docling returned FAILURE for %s: %s", filename, result.errors)
        raise DoclingError("The document could not be read. Please try another file.", 422)

    document = result.document

    # Shares _convert_lock: the recogniser holds ONNX sessions that, like
    # docling's models, should only be driven by one thread at a time.
    with _convert_lock:
        formulas = _fill_formulas(document)
    if formulas.get("found"):
        log.info("formulas in %s: %s", filename, formulas)

    markdown, page_failed = _render_pages(document)
    markdown = _promote_display_math(markdown)
    if not markdown.strip():
        raise DoclingError("That document appears to be empty.", 422)

    return {
        "filename": filename,
        "markdown": markdown,
        "pages": len(document.pages) or 1,
        "partial": page_failed or result.status == ConversionStatus.PARTIAL_SUCCESS,
        "formulas": formulas,
    }
