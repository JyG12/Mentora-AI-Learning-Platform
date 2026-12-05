"""Typed models mirroring the Supabase schema (migrations/ is the source of truth).

These are validation/typing layers only -- schema changes happen in SQL
migrations, never here.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Optional
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, Field


class ContentType(str, Enum):
    COURSE_OUTLINE = "course_outline"
    LECTURE_NOTES = "lecture_notes"
    TUTORIAL = "tutorial"
    QUIZ = "quiz"
    MIDTERM = "midterm"
    FINAL = "final"


class WeekType(str, Enum):
    TEACHING = "teaching"
    RECESS = "recess"
    FINALS = "finals"


class IngestionStatus(str, Enum):
    PENDING = "pending"
    UPLOADING = "uploading"
    EXTRACTING = "extracting"
    SAVING = "saving"
    DONE = "done"
    FAILED = "failed"


class OutcomeStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class OutcomeSource(str, Enum):
    AI = "ai"
    USER = "user"


class AssessmentKind(str, Enum):
    QUIZ = "quiz"
    MIDTERM = "midterm"
    FINAL = "final"
    ASSIGNMENT = "assignment"
    PROJECT = "project"
    TUTORIAL = "tutorial"
    OTHER = "other"


class QuestionKind(str, Enum):
    MCQ = "mcq"
    FLASHCARD = "flashcard"
    SHORT_ANSWER = "short_answer"


class QuestionSource(str, Enum):
    AI = "ai"
    USER = "user"


class User(BaseModel):
    """App profile row. user_id is the Auth0 user id (e.g. "auth0|..."); the
    row is created by the backend at sign-up (auth.py /api/register)."""

    user_id: str
    user_email: str
    created_at: datetime
    full_name: Optional[str] = None
    school: Optional[str] = None
    year_of_study: Optional[int] = Field(default=None, ge=1, le=6)
    first_module: Optional[str] = None
    daily_goal_minutes: Optional[int] = Field(default=None, ge=1)
    reminder_time: Optional[time] = None


class Workspace(BaseModel):
    workspace_id: UUID
    user_id: str  # Auth0 user id, see User
    name: str
    semester: str
    start_date: Optional[date] = None
    created_at: datetime


class Module(BaseModel):
    """A classroom in the frontend (20260923000100_classrooms.sql): name is
    the display title (the code when null), color the folder colour."""

    module_id: UUID
    workspace_id: UUID
    module_code: str
    created_at: datetime
    name: Optional[str] = None
    color: Optional[str] = None
    last_accessed_at: Optional[datetime] = None


class ModuleContent(BaseModel):
    content_id: UUID
    module_id: UUID
    content_type: ContentType
    title: str
    body: Optional[str] = None
    file_url: Optional[str] = None
    week_number: Optional[int] = Field(default=None, ge=1, le=13)
    created_at: datetime
    # What AI read off the upload (20260923000000_course_plan.sql).
    summary: Optional[str] = None
    question_types: list[str] = []
    question_trends: Optional[str] = None
    week_confirmed: bool = False
    # First 6000 characters of body (generated column) and the deck's topics.
    excerpt: Optional[str] = None
    topics: list[str] = []


class LectureNotes(BaseModel):
    content_id: UUID
    lecture_number: Optional[int] = Field(default=None, ge=1)
    topics: list[str] = []
    summary: Optional[str] = None
    slides_url: Optional[str] = None


class Tutorial(BaseModel):
    content_id: UUID
    tutorial_number: Optional[int] = Field(default=None, ge=1)
    questions_url: Optional[str] = None
    solutions_url: Optional[str] = None
    due_date: Optional[date] = None
    completed: bool = False


class Quiz(BaseModel):
    content_id: UUID
    quiz_number: Optional[int] = Field(default=None, ge=1)
    quiz_date: Optional[date] = None
    duration_minutes: Optional[int] = Field(default=None, ge=1)
    weight_percent: Optional[float] = Field(default=None, ge=0, le=100)
    max_score: Optional[float] = Field(default=None, gt=0)
    score: Optional[float] = Field(default=None, ge=0)
    topics_covered: list[str] = []


class Exam(BaseModel):
    content_id: UUID
    content_type: ContentType  # MIDTERM or FINAL
    exam_date: Optional[date] = None
    start_time: Optional[time] = None
    venue: Optional[str] = None
    duration_minutes: Optional[int] = Field(default=None, ge=1)
    weight_percent: Optional[float] = Field(default=None, ge=0, le=100)
    max_score: Optional[float] = Field(default=None, gt=0)
    score: Optional[float] = Field(default=None, ge=0)
    topics_covered: list[str] = []
    past_paper_urls: list[str] = []


class SemesterWeek(BaseModel):
    week_id: UUID
    workspace_id: UUID
    position: int = Field(ge=1, le=17)
    week_type: WeekType
    teaching_week: Optional[int] = Field(default=None, ge=1, le=13)
    label: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class Ingestion(BaseModel):
    """One uploaded PDF working its way through the pipeline.

    module_id is null until the module is resolved -- the uploader may leave it
    to the module_code the ai service reads off the document.
    """

    ingestion_id: UUID
    user_id: str  # Auth0 user id, see User
    workspace_id: UUID
    module_id: Optional[UUID] = None
    filename: str
    storage_path: Optional[str] = None
    status: IngestionStatus
    error: Optional[str] = None
    content_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class LearningOutcome(BaseModel):
    """One line of a course outline's learning-outcome checklist.

    status is the student's tick or cross; source distinguishes the ones
    Claude extracted from the ones the student added themselves.
    """

    outcome_id: UUID
    # The classroom it belongs to; content_id is only where it was extracted from.
    module_id: UUID
    content_id: Optional[UUID] = None
    position: int = Field(ge=1)
    outcome_text: str
    completed: bool = False
    status: OutcomeStatus = OutcomeStatus.PENDING
    source: OutcomeSource = OutcomeSource.AI
    created_at: datetime
    teaching_week: Optional[int] = Field(default=None, ge=1, le=13)


class ModuleWeek(BaseModel):
    """One teaching week of a module's plan (whiteboard "Table 2"): topics
    from the syllabus, editable and confirmable by the student, linked to
    the upload for that week once one is matched."""

    module_id: UUID
    teaching_week: int = Field(ge=1, le=13)
    lecture_topic: Optional[str] = None
    tutorial_topic: Optional[str] = None
    lecture_content_id: Optional[UUID] = None
    tutorial_content_id: Optional[UUID] = None
    source_content_id: Optional[UUID] = None
    confirmed: bool = False
    created_at: datetime
    updated_at: datetime


class Assessment(BaseModel):
    """A planned assessment from the syllabus. due_date is null until the
    student confirms the exact day; teaching_week gives the range."""

    assessment_id: UUID
    module_id: UUID
    name: str
    kind: AssessmentKind = AssessmentKind.OTHER
    teaching_week: Optional[int] = Field(default=None, ge=1, le=13)
    due_date: Optional[date] = None
    weight_percent: Optional[float] = Field(default=None, ge=0, le=100)
    content_id: Optional[UUID] = None
    source_content_id: Optional[UUID] = None
    confirmed: bool = False
    created_at: datetime
    updated_at: datetime


class Question(BaseModel):
    """A generated (or student-written) question in the module's bank.
    For mcq, options holds the choices and answer the index of the right
    one; for short_answer, keywords is what a good answer contains and
    answer the model answer; for flashcard, answer is the back of the card."""

    question_id: UUID
    module_id: UUID
    content_id: Optional[UUID] = None
    teaching_week: Optional[int] = Field(default=None, ge=1, le=13)
    outcome_id: Optional[UUID] = None
    kind: QuestionKind
    prompt: str
    options: list[str] = []
    answer: str
    explanation: Optional[str] = None
    keywords: list[str] = []
    source: QuestionSource = QuestionSource.AI
    created_at: datetime


class Attempt(BaseModel):
    """One answer by one student. score is 0..1 whatever the kind, so
    user_week_mastery can average across them."""

    attempt_id: UUID
    user_id: str  # Auth0 user id, see User
    question_id: UUID
    answer: Optional[str] = None
    score: float = Field(ge=0, le=1)
    mode: Optional[str] = None
    answered_at: datetime


class CalendarEventType(str, Enum):
    """The label CalendarView colours each chip and dot by."""

    LECTURE = "Lecture"
    TUTORIAL = "Tutorial"
    QUIZ = "Quiz"
    EXAM = "Exam"
    DEADLINE = "Deadline"
    REVISION = "Revision"


class CalendarEventSource(str, Enum):
    APP = "app"  # created here; we may edit it, and it is written to Google
    GOOGLE = "google"  # imported from Google; read-only on our side


class CalendarEvent(BaseModel):
    """One event in the student's calendar, shown in CalendarView.

    Both sources live in this one table. The backend owns the Google
    relationship -- it holds the refresh token and mirrors the student's Google
    events in with source="google", keyed by google_event_id -- so the frontend
    gets one merged list and never talks to Google itself.

    The interval is half-open, [starts_at, ends_at); all_day only says how the
    frontend should draw it.
    """

    event_id: UUID
    user_id: str  # Auth0 user id, see User
    workspace_id: Optional[UUID] = None
    module_id: Optional[UUID] = None
    title: str
    description: Optional[str] = None
    location: Optional[str] = None
    starts_at: datetime
    ends_at: datetime
    all_day: bool = False
    type: CalendarEventType = CalendarEventType.LECTURE
    # Google's colorId, "1".."11"; None is the calendar's default colour.
    color_id: Optional[str] = None
    source: CalendarEventSource = CalendarEventSource.APP
    # The Google event this row is, or mirrors. Unique per user.
    google_event_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class GoogleIntegration(BaseModel):
    """A student's connected Google account.

    The token columns hold Fernet ciphertext, never a usable token, and are
    deliberately not modelled here: nothing outside google_calendar.py should
    be handling them. disconnected_at is set when Google reports invalid_grant
    -- the student revoked access from their side -- so the UI can say
    "reconnect" rather than silently failing to sync.
    """

    user_id: str  # Auth0 user id, see User
    scopes: str
    google_email: Optional[str] = None
    calendar_timezone: Optional[str] = None
    disconnected_at: Optional[datetime] = None
    connected_at: datetime
    updated_at: datetime
