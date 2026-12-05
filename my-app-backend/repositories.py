"""Data access for the Supabase tables, returning typed models.

Thin wrappers over the Supabase REST client. Note: multi-step writes
(content + its detail row) are two API calls, not one transaction; the
detail insert failing leaves the parent row behind.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from models import (
    ContentType,
    Exam,
    LectureNotes,
    Module,
    ModuleContent,
    Quiz,
    SemesterWeek,
    Tutorial,
    User,
    Workspace,
)
from supabase_client import get_supabase_admin as get_supabase


def _insert(table: str, row: dict) -> dict:
    return get_supabase().table(table).insert(row).execute().data[0]


# -- users --------------------------------------------------------------


# Auth is Auth0, so Supabase cannot identify the caller: every query runs
# with the secret key (bypasses RLS) and callers pass the Auth0 user id
# (g.user_id from auth.require_auth) to scope reads and writes.


def create_user(user_id: str, email: str, **profile) -> User:
    """Create the app profile row for an Auth0 user (auth.py does this at
    sign-up). Idempotent: an existing row is updated."""
    row = {"user_id": user_id, "user_email": email, **profile}
    data = get_supabase().table("users").upsert(row, on_conflict="user_id").execute().data
    return User.model_validate(data[0])


def get_user(user_id: str) -> User | None:
    data = get_supabase().table("users").select("*").eq("user_id", user_id).execute().data
    return User.model_validate(data[0]) if data else None


def get_user_by_email(email: str) -> User | None:
    data = (
        get_supabase().table("users").select("*").eq("user_email", email).execute().data
    )
    return User.model_validate(data[0]) if data else None


# -- workspaces ---------------------------------------------------------


def create_workspace(
    user_id: str, name: str, semester: str, start_date: date | None = None
) -> Workspace:
    row = {
        "user_id": user_id,
        "name": name,
        "semester": semester,
        "start_date": start_date.isoformat() if start_date else None,
    }
    return Workspace.model_validate(_insert("workspaces", row))


def list_workspaces(user_id: str) -> list[Workspace]:
    data = (
        get_supabase()
        .table("workspaces")
        .select("*")
        .eq("user_id", user_id)
        .order("created_at")
        .execute()
        .data
    )
    return [Workspace.model_validate(r) for r in data]


def list_semester_weeks(workspace_id: UUID) -> list[SemesterWeek]:
    data = (
        get_supabase()
        .table("semester_weeks")
        .select("*")
        .eq("workspace_id", str(workspace_id))
        .order("position")
        .execute()
        .data
    )
    return [SemesterWeek.model_validate(r) for r in data]


# -- modules ------------------------------------------------------------


def create_module(workspace_id: UUID, module_code: str) -> Module:
    row = {"workspace_id": str(workspace_id), "module_code": module_code}
    return Module.model_validate(_insert("modules", row))


def list_modules(workspace_id: UUID) -> list[Module]:
    data = (
        get_supabase()
        .table("modules")
        .select("*")
        .eq("workspace_id", str(workspace_id))
        .order("module_code")
        .execute()
        .data
    )
    return [Module.model_validate(r) for r in data]


# -- module contents ----------------------------------------------------


def create_content(
    module_id: UUID,
    content_type: ContentType,
    title: str,
    *,
    body: str | None = None,
    file_url: str | None = None,
    week_number: int | None = None,
) -> ModuleContent:
    row = {
        "module_id": str(module_id),
        "content_type": content_type.value,
        "title": title,
        "body": body,
        "file_url": file_url,
        "week_number": week_number,
    }
    return ModuleContent.model_validate(_insert("module_contents", row))


def list_contents(
    module_id: UUID,
    *,
    content_type: ContentType | None = None,
    week_number: int | None = None,
) -> list[ModuleContent]:
    query = (
        get_supabase().table("module_contents").select("*").eq("module_id", str(module_id))
    )
    if content_type is not None:
        query = query.eq("content_type", content_type.value)
    if week_number is not None:
        query = query.eq("week_number", week_number)
    data = query.order("week_number", desc=False).execute().data
    return [ModuleContent.model_validate(r) for r in data]


# -- content detail rows ------------------------------------------------


def add_lecture_notes_detail(content: ModuleContent, **fields) -> LectureNotes:
    row = {"content_id": str(content.content_id), **fields}
    return LectureNotes.model_validate(_insert("lecture_notes", row))


def add_tutorial_detail(content: ModuleContent, **fields) -> Tutorial:
    if isinstance(fields.get("due_date"), date):
        fields["due_date"] = fields["due_date"].isoformat()
    row = {"content_id": str(content.content_id), **fields}
    return Tutorial.model_validate(_insert("tutorials", row))


def add_quiz_detail(content: ModuleContent, **fields) -> Quiz:
    if isinstance(fields.get("quiz_date"), date):
        fields["quiz_date"] = fields["quiz_date"].isoformat()
    row = {"content_id": str(content.content_id), **fields}
    return Quiz.model_validate(_insert("quizzes", row))


def add_exam_detail(content: ModuleContent, **fields) -> Exam:
    if isinstance(fields.get("exam_date"), date):
        fields["exam_date"] = fields["exam_date"].isoformat()
    row = {
        "content_id": str(content.content_id),
        "content_type": content.content_type.value,
        **fields,
    }
    return Exam.model_validate(_insert("exams", row))


# -- Person 4: server-only chunk pipeline --------------------------------


def _pipeline_client(client=None):
    from supabase_client import get_supabase_admin
    return client if client is not None else get_supabase_admin()


def get_chunk_extraction(extraction_id: UUID, *, client=None) -> dict | None:
    data = (_pipeline_client(client).table("document_extractions")
            .select("extraction_id,document_id,status").eq("extraction_id", str(extraction_id))
            .execute().data)
    return data[0] if data else None


def replace_extraction_chunks(extraction_id: UUID, rows: list[dict], *, client=None) -> list[dict]:
    return _pipeline_client(client).rpc("replace_extraction_chunks", {
        "p_extraction_id": str(extraction_id), "p_chunks": rows,
    }).execute().data


def match_chunks(query_embedding: list[float], document_ids: list[UUID], k: int = 10, *, client=None) -> list[dict]:
    """Caller must verify ownership of every supplied document ID."""
    from chunking import validate_embedding
    if type(k) is not int or not 1 <= k <= 100:
        raise ValueError("k must be between 1 and 100")
    return _pipeline_client(client).rpc("match_chunks", {
        "query_embedding": validate_embedding(query_embedding),
        "document_ids": [str(UUID(str(value))) for value in document_ids], "k": k,
    }).execute().data
