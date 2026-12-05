"""Cut a PDF into runs of pages, so a long one can be read several runs at once.

Gemini transcribes a document at the speed it can write, so a sixty page PDF
sent whole is one call of several minutes. Sent as ten runs of six pages, the
runs are read side by side and the wait is the slowest run, not the sum.

Splitting also gets a big file under the inline request cap: no single run has
to carry the whole document. A run that is still too large is halved until it
fits, down to one page.

    split(data, pages_per_batch, max_bytes) -> [Batch(first, last, data), ...]

pypdf is pure Python and small, so this ships on Render's free plan.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from pypdf import PdfReader, PdfWriter


class PdfSplitError(Exception):
    """The PDF could not be opened or cut up; the message is fit for the student."""


@dataclass(frozen=True)
class Batch:
    """Pages `first` to `last` of the original, numbered from 1, as their own PDF."""

    first: int
    last: int
    data: bytes


def _open(data: bytes) -> PdfReader:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise PdfSplitError("This PDF is password protected. Remove the password and upload it again.")
        len(reader.pages)  # a broken page tree surfaces here rather than mid-split
    except PdfSplitError:
        raise
    except Exception as err:  # noqa: BLE001 - pypdf raises many types for a damaged file
        raise PdfSplitError("This PDF could not be opened. It may be damaged.") from err
    return reader


def page_count(data: bytes) -> int:
    return len(_open(data).pages)


def _write(reader: PdfReader, first: int, last: int) -> bytes:
    writer = PdfWriter()
    for index in range(first - 1, last):
        writer.add_page(reader.pages[index])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def split(data: bytes, pages_per_batch: int, max_bytes: int) -> list[Batch]:
    """The document as consecutive runs of at most `pages_per_batch` pages,
    each no larger than `max_bytes`."""
    reader = _open(data)
    total = len(reader.pages)
    batches: list[Batch] = []

    def add(first: int, last: int) -> None:
        try:
            piece = _write(reader, first, last)
        except Exception as err:  # noqa: BLE001
            raise PdfSplitError("This PDF could not be opened. It may be damaged.") from err
        if len(piece) <= max_bytes:
            batches.append(Batch(first, last, piece))
        elif first == last:
            raise PdfSplitError(f"Page {first} is too large to read. Try compressing the PDF.")
        else:
            middle = (first + last) // 2
            add(first, middle)
            add(middle + 1, last)

    for first in range(1, total + 1, pages_per_batch):
        add(first, min(first + pages_per_batch - 1, total))
    return batches
