"""Ingestion: file the extracted document under the user's module and index
it for retrieval.

    module_contents  (title = filename, body = markdown)
      -> documents             (the upload; original kept in the originals bucket, storage.py)
        -> document_extractions (page/block payload, inline or in the extractions bucket)
          -> chunks             (walter's chunker + Gemini embeddings)

Every call starts from the verified Auth0 user id. A module_id is only used
after checking the module sits in one of the caller's workspaces; without one
the upload goes into a module named by `module_code` in the user's default
workspace, created on first use so the very first upload just works.

Storage of the original and chunking are best effort: if the bucket is
missing or embedding fails, the document row and its text are still saved and
the result says what was skipped.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from uuid import UUID

import repositories
import storage
from chunking import markdown_to_payload
from document_chunks import create_chunks, search_chunks
from supabase_client import get_supabase_admin

log = logging.getLogger(__name__)

DEFAULT_WORKSPACE = {"name": "My modules", "semester": "Current"}
DEFAULT_MODULE_CODE = "GENERAL"


class NotOwner(PermissionError):
    """The module does not belong to the caller."""


def user_module(user_id: str, module_id: str) -> dict | None:
    """The module row if it sits in one of the user's workspaces, else None."""
    data = (
        get_supabase_admin()
        .table("modules")
        .select("module_id, module_code, workspace_id, workspaces!inner(user_id)")
        .eq("module_id", module_id)
        .eq("workspaces.user_id", user_id)
        .limit(1)
        .execute()
        .data
    )
    return data[0] if data else None


def default_workspace(user_id: str) -> dict:
    """The user's first workspace, created on first use."""
    client = get_supabase_admin()
    rows = (
        client.table("workspaces")
        .select("workspace_id")
        .eq("user_id", user_id)
        .order("created_at")
        .limit(1)
        .execute()
        .data
    )
    if rows:
        return rows[0]
    return client.table("workspaces").insert({"user_id": user_id, **DEFAULT_WORKSPACE}).execute().data[0]


def resolve_module(user_id: str, module_id: str | None, module_code: str | None) -> dict:
    """Find or create the module an upload belongs to. Raises NotOwner when
    module_id is someone else's."""
    if module_id:
        module = user_module(user_id, module_id)
        if module is None:
            raise NotOwner(module_id)
        return module
    code = (module_code or "").strip().upper()[:32] or DEFAULT_MODULE_CODE
    client = get_supabase_admin()
    workspace = default_workspace(user_id)
    rows = (
        client.table("modules")
        .select("module_id, module_code, workspace_id")
        .eq("workspace_id", workspace["workspace_id"])
        .eq("module_code", code)
        .limit(1)
        .execute()
        .data
    )
    if rows:
        return rows[0]
    return (
        client.table("modules")
        .insert({"workspace_id": workspace["workspace_id"], "module_code": code, "name": code})
        .execute()
        .data[0]
    )


# -- filing an upload under its content type ------------------------------

# "Lecture 4", "L04", "Tutorial 2", "Tut 2", "Quiz 3", "Week 7", "W7".
_NUMBER_PATTERNS = {
    "lecture_notes": r"(?:lecture|lect|lec|\bl)\s*[-_]?\s*(\d{1,2})\b",
    "tutorial": r"(?:tutorial|tut|\bt)\s*[-_]?\s*(\d{1,2})\b",
    "quiz": r"(?:quiz|qz|\bq)\s*[-_]?\s*(\d{1,2})\b",
}
_WEEK_PATTERN = r"(?:week|wk|\bw)\s*[-_]?\s*(\d{1,2})\b"
# "Tutorials 1 - 7", "Week 8-12", "Lectures 3 to 5": a span of weeks.
_RANGE_PATTERN = r"(?:tutorials?|tuts?|lectures?|lects?|weeks?|wks?)\s*[-_]?\s*(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\b"

# The detail table each content type extends, and the column its number goes in.
# course_outline has none: an outline produces learning_outcomes instead.
DETAIL_TABLES = {
    "lecture_notes": ("lecture_notes", "lecture_number"),
    "tutorial": ("tutorials", "tutorial_number"),
    "quiz": ("quizzes", "quiz_number"),
    "midterm": ("exams", None),
    "final": ("exams", None),
}


def _match_number(pattern: str, text: str) -> int | None:
    """First 1-2 digit number the pattern finds in the filename, if sane."""
    match = re.search(pattern, text, re.IGNORECASE)
    if not match:
        return None
    value = int(match.group(1))
    return value if 1 <= value <= 99 else None


def infer_week_range(filename: str) -> tuple[int | None, int | None]:
    """(first week, last week) when the filename names a span like "1 - 7"."""
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", filename).replace("_", " ")
    match = re.search(_RANGE_PATTERN, stem, re.IGNORECASE)
    if not match:
        return None, None
    lo, hi = int(match.group(1)), int(match.group(2))
    if not (1 <= lo <= 13 and 1 <= hi <= 13 and lo < hi):
        return None, None
    return lo, hi


def infer_filing(filename: str, content_type: str) -> tuple[int | None, int | None]:
    """(sequence number, teaching week) read off the filename.

    The student names files like "Lecture 4 - Control Charts.pdf" or
    "CE2003 Week 7 tutorial.pdf", which is enough to file the upload without
    asking. Both are best effort: an unreadable name simply leaves nulls, and
    the student can correct them later (module_contents.week_confirmed).
    """
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", filename).replace("_", " ")
    week = _match_number(_WEEK_PATTERN, stem)
    # Teaching weeks are 1-13 (module_contents_week_number_range); anything
    # else is a year or a stray number, so it names nothing.
    if week is not None and not 1 <= week <= 13:
        week = None
    pattern = _NUMBER_PATTERNS.get(content_type)
    number = _match_number(pattern, stem) if pattern else None
    # "Week 7 tutorial" names the tutorial by its week when nothing else does.
    if number is None and content_type in _NUMBER_PATTERNS:
        number = week
    return number, week


def add_detail_row(content: dict, number: int | None) -> str | None:
    """Insert the type-specific detail row for a stored upload.

    Every content type except course_outline extends exactly one detail table
    (migrations/20260902000001_content_type_details.sql), and the composite
    foreign key means the row can only attach to a content row of the matching
    type. Returns the table written, or None when the type has no detail table.
    """
    content_type = content["content_type"]
    target = DETAIL_TABLES.get(content_type)
    if target is None:
        return None
    table, number_column = target
    record = repositories.ModuleContent.model_validate(content)
    if content_type == "lecture_notes":
        repositories.add_lecture_notes_detail(record, lecture_number=number)
    elif content_type == "tutorial":
        repositories.add_tutorial_detail(record, tutorial_number=number)
    elif content_type == "quiz":
        repositories.add_quiz_detail(record, quiz_number=number)
    else:
        # Midterms and finals share the exams table; content_type tells them
        # apart and add_exam_detail copies it across. Dates and weights come
        # from the syllabus or the student, not the filename.
        repositories.add_exam_detail(record)
    return table


def ingest_document(
    *,
    user_id: str,
    module: dict,
    content_type: str,
    filename: str,
    mime_type: str,
    data: bytes,
    markdown: str,
    extractor: str,
    page_count: int | None = None,
) -> dict:
    """Store the extracted document and index it. Returns ids and chunk count."""
    client = get_supabase_admin()
    payload = markdown_to_payload(markdown)
    result: dict = {"module_id": module["module_id"], "module_code": module.get("module_code"), "chunks": 0}

    # File it under its type: the sequence number and teaching week read off
    # the filename, then the detail row for that type.
    number, week = infer_filing(filename, content_type)
    range_from, range_to = infer_week_range(filename)
    if range_from is not None:
        week, number = range_from, number if number != range_from else None
    content = (
        client.table("module_contents")
        .insert(
            {
                "module_id": module["module_id"],
                "content_type": content_type,
                "title": filename,
                "body": markdown,
                "week_number": week,
                "week_to": range_to,
            }
        )
        .execute()
        .data[0]
    )
    result["content_id"] = content["content_id"]
    result["week_number"] = week
    result["week_to"] = range_to
    # Best effort: a missing detail row must not lose the document itself.
    try:
        table = add_detail_row(content, number)
        if table:
            result["detail_table"] = table
            result["detail_number"] = number
    except Exception as err:  # noqa: BLE001
        log.exception("Could not file %s under its %s detail table", filename, content_type)
        result["detail_error"] = str(err)

    # The original file goes to the private originals bucket (max's
    # storage.py), which also creates the documents row. If the bucket is not
    # there yet, keep the row without a file so the text is still stored.
    try:
        document = storage.upload_original(
            content["content_id"], filename, data, mime_type=mime_type, uploaded_by=user_id, page_count=page_count
        )
        result["storage_path"] = f"{document['storage_bucket']}/{document['storage_path']}"
    except Exception as err:  # noqa: BLE001
        log.exception("Could not store the original of %s", filename)
        result["original_error"] = str(err)
        document = (
            client.table("documents")
            .insert(
                {
                    "content_id": content["content_id"],
                    "original_filename": filename,
                    "mime_type": mime_type,
                    "size_bytes": len(data),
                    "page_count": page_count,
                    "uploaded_by": user_id,
                }
            )
            .execute()
            .data[0]
        )
    result["document_id"] = document["document_id"]

    extraction = (
        client.table("document_extractions")
        .insert(
            {
                "document_id": document["document_id"],
                "extractor": extractor,
                "status": "succeeded",
                "is_active": True,
                "completed_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        .execute()
        .data[0]
    )
    result["extraction_id"] = extraction["extraction_id"]

    # Inline up to EXTRACTION_INLINE_MAX_BYTES, otherwise the extractions
    # bucket; same fallback to inline if the bucket is missing.
    try:
        storage.save_extraction_payload(extraction["extraction_id"], payload)
    except Exception as err:  # noqa: BLE001
        log.exception("Could not save the extraction payload for %s", filename)
        result["payload_error"] = str(err)
        client.table("document_extractions").update({"payload": payload, "payload_uri": None}).eq(
            "extraction_id", extraction["extraction_id"]
        ).execute()
    try:
        rows = create_chunks(extraction["extraction_id"], get_extraction_payload=lambda _id: payload)
        result["chunks"] = len(rows)
    except Exception as err:  # noqa: BLE001 - the upload is stored; say why search will miss it
        log.exception("Chunking failed for document %s", document["document_id"])
        result["chunking_error"] = str(err)
    return result


def module_document_ids(user_id: str, module_id: str) -> list[UUID]:
    """Documents in a module the user owns; empty when it is not theirs."""
    if user_module(user_id, module_id) is None:
        return []
    data = (
        get_supabase_admin()
        .table("documents")
        .select("document_id, module_contents!inner(module_id)")
        .eq("module_contents.module_id", module_id)
        .execute()
        .data
    )
    return [UUID(d["document_id"]) for d in data]


def relevant_passages(user_id: str, module_id: str, question: str, k: int = 8) -> list[dict]:
    """The chunks of the user's module closest to the question."""
    ids = module_document_ids(user_id, module_id)
    if not ids:
        return []
    return search_chunks(question, ids, k)
