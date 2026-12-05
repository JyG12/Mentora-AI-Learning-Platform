"""Original document storage and extraction payload storage.

The only place that knows where files and extraction JSON physically live.
Buckets come from migrations/20260915000100_storage_buckets.sql; the
documents and document_extractions tables come from the schema migration.

Path scheme (originals and extractions private, avatars public read):
  originals/{workspace_id}/{module_id}/{document_id}/{filename}
  extractions/{workspace_id}/{module_id}/{document_id}/{extraction_id}.json
  avatars/{user folder}/{uuid}.{jpg|png|webp}   (migrations/20261016000000_avatars.sql)

Uses the secret-key client, so HTTP routes must check that the caller owns
the content/document before calling in.

Out of scope here: calling Gemini, interpreting blocks, chunking, version
activation, and actually deleting originals (only cleanup_eligible_at is set).
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from supabase_client import get_supabase_admin

ORIGINALS_BUCKET = "originals"
EXTRACTIONS_BUCKET = "extractions"
AVATARS_BUCKET = "avatars"

DOCUMENTS_TABLE = "documents"
EXTRACTIONS_TABLE = "document_extractions"


class ContentNotFound(LookupError):
    pass


class DocumentNotFound(LookupError):
    pass


class ExtractionNotFound(LookupError):
    pass


# -- config ---------------------------------------------------------------

# Read at call time, not import time, so values from .env.local (loaded in
# app.py after imports) are picked up.


def inline_payload_max_bytes() -> int:
    """Payloads up to this size (UTF-8 JSON bytes) stay in the payload column."""
    return int(os.environ.get("EXTRACTION_INLINE_MAX_BYTES", 1024 * 1024))


def cleanup_grace_period() -> timedelta:
    """Delay between an original becoming eligible and cleanup_eligible_at."""
    return timedelta(hours=float(os.environ.get("ORIGINAL_CLEANUP_GRACE_HOURS", 0)))


# -- paths ----------------------------------------------------------------


def _safe_filename(filename: str) -> str:
    """Storage keys reject some characters; keep names readable but safe."""
    name = unicodedata.normalize("NFKC", filename).replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
    return name[:200] or "file"


def _document_prefix(workspace_id: Any, module_id: Any, document_id: Any) -> str:
    return f"{workspace_id}/{module_id}/{document_id}"


def _split_uri(uri: str) -> tuple[str, str]:
    """'extractions/a/b/c.json' -> ('extractions', 'a/b/c.json')."""
    bucket, _, path = uri.partition("/")
    if not bucket or not path:
        raise ValueError(f"Malformed storage uri: {uri!r}")
    return bucket, path


# -- extraction payloads --------------------------------------------------


def save_extraction_payload(extraction_id: UUID | str, payload: Any) -> None:
    """Store an extraction's JSON, inline or in the extractions bucket by size.

    The document_extractions row must already exist. Afterwards exactly one of
    payload / payload_uri is set. Does not touch status, is_active or
    completed_at; the caller owns those.
    """
    if payload is None:
        raise ValueError("payload must not be None")

    client = get_supabase_admin()
    result = (
        client.table(EXTRACTIONS_TABLE)
        .select(
            "extraction_id, document_id, "
            "documents(module_contents(module_id, modules(workspace_id)))"
        )
        .eq("extraction_id", str(extraction_id))
        .maybe_single()
        .execute()
    )
    if result is None or not result.data:
        raise ExtractionNotFound(str(extraction_id))

    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    if len(encoded) <= inline_payload_max_bytes():
        update = {"payload": payload, "payload_uri": None}
    else:
        content = result.data["documents"]["module_contents"]
        prefix = _document_prefix(
            content["modules"]["workspace_id"], content["module_id"], result.data["document_id"]
        )
        path = f"{prefix}/{extraction_id}.json"
        # Upload first: if the row update then fails, the row still points at
        # its previous payload and the object is merely unreferenced.
        client.storage.from_(EXTRACTIONS_BUCKET).upload(
            path,
            encoded,
            {"content-type": "application/json", "upsert": "true"},
        )
        update = {"payload": None, "payload_uri": f"{EXTRACTIONS_BUCKET}/{path}"}

    client.table(EXTRACTIONS_TABLE).update(update).eq("extraction_id", str(extraction_id)).execute()


def get_extraction_payload(extraction_id: UUID | str) -> Any | None:
    """Load an extraction's JSON wherever it lives. None if nothing is saved
    (e.g. a pending or failed row)."""
    client = get_supabase_admin()
    result = (
        client.table(EXTRACTIONS_TABLE)
        .select("payload, payload_uri")
        .eq("extraction_id", str(extraction_id))
        .maybe_single()
        .execute()
    )
    if result is None or not result.data:
        raise ExtractionNotFound(str(extraction_id))

    if result.data["payload_uri"]:
        bucket, path = _split_uri(result.data["payload_uri"])
        return json.loads(client.storage.from_(bucket).download(path))
    return result.data["payload"]


# -- originals ------------------------------------------------------------


def upload_original(
    content_id: UUID | str,
    filename: str,
    data: bytes,
    *,
    mime_type: str | None = None,
    uploaded_by: UUID | str | None = None,
    retain_original: bool = True,
    page_count: int | None = None,
) -> dict:
    """Store an original file under its module_contents row and create the
    documents row. Returns the inserted documents row."""
    client = get_supabase_admin()
    content = (
        client.table("module_contents")
        .select("content_id, module_id, modules(workspace_id)")
        .eq("content_id", str(content_id))
        .maybe_single()
        .execute()
    )
    if content is None or not content.data:
        raise ContentNotFound(str(content_id))

    document_id = uuid4()
    prefix = _document_prefix(
        content.data["modules"]["workspace_id"], content.data["module_id"], document_id
    )
    path = f"{prefix}/{_safe_filename(filename)}"

    client.storage.from_(ORIGINALS_BUCKET).upload(
        path,
        data,
        {"content-type": mime_type or "application/octet-stream", "upsert": "false"},
    )

    row = {
        "document_id": str(document_id),
        "content_id": str(content_id),
        "storage_bucket": ORIGINALS_BUCKET,
        "storage_path": path,
        "original_filename": filename,
        "mime_type": mime_type,
        "size_bytes": len(data),
        "retain_original": retain_original,
        "page_count": page_count,
        "uploaded_by": str(uploaded_by) if uploaded_by else None,
    }
    try:
        return client.table(DOCUMENTS_TABLE).insert(row).execute().data[0]
    except Exception:
        # Roll back our own upload so a failed insert leaves no orphan.
        try:
            client.storage.from_(ORIGINALS_BUCKET).remove([path])
        except Exception:
            pass
        raise


# -- avatars --------------------------------------------------------------

# Matches the avatars bucket's file_size_limit in the migration.
AVATAR_MAX_BYTES = 2 * 1024 * 1024

_AVATAR_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def sniff_image_type(data: bytes) -> str | None:
    """The image type from the file's leading bytes, or None if it is not a
    JPEG, PNG or WebP. The browser's declared type is never trusted."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _avatar_folder(user_id: str) -> str:
    """Auth0 ids look like 'auth0|abc'; Storage keys refuse '|'."""
    return re.sub(r"[^\w\-]", "_", user_id)


def upload_avatar(user_id: str, data: bytes, mime_type: str) -> str:
    """Store a profile photo under a fresh name; returns its public URL."""
    path = f"{_avatar_folder(user_id)}/{uuid4()}.{_AVATAR_EXTENSIONS[mime_type]}"
    bucket = get_supabase_admin().storage.from_(AVATARS_BUCKET)
    bucket.upload(
        path,
        data,
        # The name is never reused, so the object can be cached for good.
        {"content-type": mime_type, "cache-control": "31536000", "upsert": "false"},
    )
    return bucket.get_public_url(path)


def delete_avatar(user_id: str, url: str | None) -> None:
    """Remove the photo behind a public URL from upload_avatar. Anything that
    is not one of this user's avatars is left alone."""
    marker = f"/object/public/{AVATARS_BUCKET}/"
    if not url or marker not in url:
        return
    path = url.split(marker, 1)[1].split("?", 1)[0]
    if not path.startswith(_avatar_folder(user_id) + "/"):
        return
    get_supabase_admin().storage.from_(AVATARS_BUCKET).remove([path])


# -- retention ------------------------------------------------------------


def refresh_cleanup_eligibility(document_id: UUID | str) -> dict:
    """Recompute documents.cleanup_eligible_at. Never deletes anything.

    Eligible when retain_original is false AND the document has an active,
    succeeded extraction. Call after changing retain_original and after an
    extraction version is activated. Returns the documents row.
    """
    client = get_supabase_admin()
    doc = (
        client.table(DOCUMENTS_TABLE)
        .select("*")
        .eq("document_id", str(document_id))
        .maybe_single()
        .execute()
    )
    if doc is None or not doc.data:
        raise DocumentNotFound(str(document_id))

    has_active_success = bool(
        client.table(EXTRACTIONS_TABLE)
        .select("extraction_id")
        .eq("document_id", str(document_id))
        .eq("is_active", True)
        .eq("status", "succeeded")
        .limit(1)
        .execute()
        .data
    )
    eligible = not doc.data["retain_original"] and has_active_success

    if eligible and doc.data["cleanup_eligible_at"] is None:
        when = datetime.now(timezone.utc) + cleanup_grace_period()
        # is_(..., "null") keeps the first timestamp if two calls race.
        data = (
            client.table(DOCUMENTS_TABLE)
            .update({"cleanup_eligible_at": when.isoformat()})
            .eq("document_id", str(document_id))
            .is_("cleanup_eligible_at", "null")
            .execute()
            .data
        )
        return data[0] if data else _get_document(document_id)
    if not eligible and doc.data["cleanup_eligible_at"] is not None:
        return (
            client.table(DOCUMENTS_TABLE)
            .update({"cleanup_eligible_at": None})
            .eq("document_id", str(document_id))
            .execute()
            .data[0]
        )
    return doc.data


def set_retain_original(document_id: UUID | str, retain: bool) -> dict:
    """Update retain_original and recompute cleanup eligibility."""
    get_supabase_admin().table(DOCUMENTS_TABLE).update({"retain_original": retain}).eq(
        "document_id", str(document_id)
    ).execute()
    return refresh_cleanup_eligibility(document_id)


def _get_document(document_id: UUID | str) -> dict:
    data = (
        get_supabase_admin()
        .table(DOCUMENTS_TABLE)
        .select("*")
        .eq("document_id", str(document_id))
        .execute()
        .data
    )
    if not data:
        raise DocumentNotFound(str(document_id))
    return data[0]
