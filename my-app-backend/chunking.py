"""Deterministic extraction chunking; no storage or Gemini dependencies."""

from dataclasses import dataclass
import math

EMBEDDING_MODEL = "text-embedding-005"
EMBEDDING_DIMENSIONS = 768
DEFAULT_MAX_CHARS = 2000
CHUNKER_VERSION = "blocks-v1"


@dataclass(frozen=True)
class ChunkDraft:
    text: str
    source_block_ids: list[str]
    chunker_version: str
    token_count: int


def validate_embedding(values):
    if not isinstance(values, list) or len(values) != EMBEDDING_DIMENSIONS:
        raise ValueError("Expected a 768-dimensional embedding")
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise ValueError("Embedding values must be finite numbers")
    norm = math.hypot(*values)
    if not norm or not math.isfinite(norm):
        raise ValueError("Embedding must have a finite nonzero norm")
    return [v / norm for v in values]


def chunk_payload(payload: dict, max_chars: int = DEFAULT_MAX_CHARS) -> list[ChunkDraft]:
    """Order pages numerically, preserve block order, and pack related blocks.

    Headings bind forward; equations bind to adjacent text when the combined
    group fits. Oversized groups/blocks split to enforce the hard character
    limit. Each fragment retains its source ID. Token counts are estimates.
    """
    if type(max_chars) is not int or not 32 <= max_chars <= DEFAULT_MAX_CHARS:
        raise ValueError("max_chars must be between 32 and 2000")
    if not isinstance(payload, dict) or not isinstance(payload.get("pages"), list):
        raise ValueError("Extraction must contain pages[]")
    pages = payload["pages"]
    page_numbers = set()
    for page in pages:
        if not isinstance(page, dict) or type(page.get("page_number")) is not int:
            raise ValueError("Each page needs an integer page_number")
        number = page["page_number"]
        if number < 1 or number in page_numbers or not isinstance(page.get("blocks"), list):
            raise ValueError("Page numbers must be positive and unique; blocks must be a list")
        page_numbers.add(number)
    blocks = []
    seen = set()
    for page in sorted(pages, key=lambda p: p["page_number"]):
        for block in page["blocks"]:
            if not isinstance(block, dict):
                raise ValueError("Each block must be an object")
            block_id, kind = block.get("block_id"), block.get("block_type")
            if not isinstance(block_id, str) or not block_id.strip() or block_id in seen:
                raise ValueError("Block IDs must be nonempty and unique")
            if not isinstance(kind, str) or not kind.strip():
                raise ValueError("Each block needs block_type")
            seen.add(block_id)
            text, latex = block.get("text", ""), block.get("latex") or ""
            if not isinstance(text, str) or not isinstance(latex, str):
                raise ValueError("Block text and latex must be strings")
            rendered = text.strip()
            if latex.strip() and latex.strip() != rendered:
                rendered = "\n".join(filter(None, [rendered, latex.strip()]))
            if rendered:
                blocks.append((rendered, block_id, kind.lower()))

    # Prefer semantic groups before packing into chunks. If a group would
    # exceed the limit, keep its parts individually (never truncate content).
    groups = []
    heading_types = {"heading", "title", "subheading"}
    equation_types = {"equation", "math", "formula"}
    for i, block in enumerate(blocks):
        related = i > 0 and (
            blocks[i - 1][2] in heading_types | equation_types
            or block[2] in equation_types
        )
        if related and groups and sum(len(b[0]) for b in groups[-1]) + 2 * len(groups[-1]) + len(block[0]) <= max_chars:
            groups[-1].append(block)
        else:
            groups.append([block])

    chunks, parts, ids = [], [], []
    version = f"{CHUNKER_VERSION}:chars={max_chars}:tokens=ceil-chars-div4"

    def flush():
        if parts:
            text = "\n\n".join(parts)
            chunks.append(ChunkDraft(text, list(dict.fromkeys(ids)), version, math.ceil(len(text) / 4)))
            parts.clear()
            ids.clear()

    for group in groups:
        text = "\n\n".join(b[0] for b in group)
        group_ids = [b[1] for b in group]
        if len(text) > max_chars:
            flush()
            # Only single oversized blocks can reach here.
            while text:
                cut = min(max_chars, len(text))
                if cut < len(text):
                    boundary = text.rfind(" ", 0, cut)
                    if boundary > cut // 2:
                        cut = boundary + 1
                fragment, text = text[:cut], text[cut:]
                parts.append(fragment)
                ids.extend(group_ids)
                flush()
            continue
        occupied = sum(map(len, parts)) + 2 * len(parts)
        if occupied + len(text) > max_chars:
            flush()
        parts.append(text)
        ids.extend(group_ids)
    flush()
    return chunks


# -- markdown adapter -------------------------------------------------------

import re as _re

_PAGE_MARK = _re.compile(r"<!--\s*page\s+(\d+)\s*-->", _re.I)


def _block_type(text: str) -> str:
    if text.startswith("#"):
        return "heading"
    if text.startswith("$$") or (text.startswith("$") and text.endswith("$") and "\n" not in text):
        return "equation"
    if text.startswith("|"):
        return "table"
    if text.startswith(("- ", "* ", "1. ")):
        return "list"
    return "paragraph"


def markdown_to_payload(markdown: str) -> dict:
    """Extractor markdown -> the pages[]/blocks[] payload chunk_payload reads.

    Pages split on the extractor's `<!-- page N -->` markers (one page when
    there are none); blocks are the blank-line separated paragraphs within a
    page. Block ids are `page_{n}_block_{i}` so a chunk's provenance points
    back to a spot in the document.
    """
    if not isinstance(markdown, str):
        raise ValueError("markdown must be a string")
    pieces = _PAGE_MARK.split(markdown)
    # split() yields [before_first_marker, n1, text1, n2, text2, ...]
    pages = []
    if pieces[0].strip():
        pages.append((None, pieces[0]))
    for i in range(1, len(pieces), 2):
        pages.append((int(pieces[i]), pieces[i + 1] if i + 1 < len(pieces) else ""))
    if not pages:
        return {"pages": []}
    out = []
    seen = set()
    next_number = 1
    for number, text in pages:
        if number is None or number in seen or number < 1:
            number = next_number
            while number in seen:
                number += 1
        seen.add(number)
        next_number = number + 1
        blocks = []
        for i, para in enumerate(_re.split(r"\n\s*\n", text), start=1):
            para = para.strip()
            if not para:
                continue
            blocks.append({
                "block_id": f"page_{number}_block_{i}",
                "block_type": _block_type(para),
                "text": para,
            })
        out.append({"page_number": number, "blocks": blocks})
    return {"pages": out}
