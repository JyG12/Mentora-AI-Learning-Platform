"""Gemini is the backend's AI provider: one server-side key, never the user's.

Every job below is called from a route that has already checked the caller:
  extract_document  file bytes -> markdown (the upload route)
  synthesise_deck   document text -> quiz, flashcards, short answers, topics
  extract_course_plan  a course outline -> its weekly plan, assessments and outcomes
  extract_academic_calendar  the school's academic calendar -> its semesters' periods
  analyse_upload    lecture notes / tutorial / past paper -> week, summary, question types
  chat              a tutor answering the student, grounded in their materials
  protege_invigilate / protege_group_turn
                    Mentora AI's agents, where the student does the teaching: one
                    marks, then one call writes every classmate's reply
  protege_student_turn / protege_resurface_question
                    the single AI student of the legacy earlier-week detour

Configuration (read at call time so .env.local, loaded in app.py, is seen):
  GEMINI_API_KEY   required; without it every call raises GeminiNotConfigured
  GEMINI_MODEL     optional, defaults to DEFAULT_MODEL
  GEMINI_EMBEDDING_MODEL  optional, defaults to DEFAULT_EMBEDDING_MODEL
  GEMINI_VERTEX    optional "true"/"false". Which API the key belongs to:
                   Vertex AI express mode or Google AI Studio. Unset, it is
                   inferred from the key: AI Studio keys start with "AIza".
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal, Optional

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field

import pdf_split
from protege_catalogue import CHALLENGES, LENGTHS, PERSONALITIES

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-2.5-flash"
# gemini-embedding-001 is blocked by this project's org policy; text-embedding-005
# is allowed and gives the 768 dimensions chunks.embedding is declared with.
DEFAULT_EMBEDDING_MODEL = "text-embedding-005"
EMBEDDING_DIMENSIONS = 768
EMBED_BATCH = 32
# One embedding call takes at most 20,000 tokens across all its texts. Dense
# notes run near three characters a token, so this leaves a wide margin.
EMBED_BATCH_CHARS = 24_000

# Inline request bodies are capped at 20MB by the API; larger files go through
# the Files API first.
INLINE_MAX_BYTES = 15 * 1024 * 1024

# A PDF longer than this is cut into runs of this many pages and the runs are
# read side by side (pdf_split). Gemini writes a transcription at a fixed
# pace, so one call for a long document is minutes; several short ones are not.
PAGES_PER_BATCH = 6
# Transcription calls in flight at once, across every upload being read: three
# jobs run together (ingestion_jobs), and each must not bring its own six.
EXTRACT_PARALLEL = 4
# The most Gemini may write for one page. A dense page of notes is around a
# thousand tokens; without a ceiling, a page it gets stuck on (usually a busy
# figure or table) is written out over and over to the model's own limit,
# which takes minutes and spends the whole quota, so every call after it is
# refused. A run that reaches its ceiling is read again a page at a time.
TOKENS_PER_PAGE = 3000
TOKENS_ONE_PAGE = 6000
TOKENS_MAX = 65536
# How long one upload keeps trying while the API says it is over quota before
# the upload fails. The quota refills by the minute, so a refusal is a reason
# to slow down, not to stop: see _Throttle.
EXTRACT_PATIENCE_SECONDS = 12 * 60
# The first pause after a refusal, doubling up to the longest while they go on.
EXTRACT_PAUSE_SECONDS = 10.0
EXTRACT_PAUSE_MAX_SECONDS = 60.0

# What Gemini reads natively. Office formats are not on the list; they need a
# converter (the docling ai service) in front.
DOCUMENT_MIME_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/heic",
    "image/heif",
    "text/plain",
    "text/markdown",
    "text/csv",
    "text/html",
}
TEXT_MIME_TYPES = {"text/plain", "text/markdown", "text/csv", "text/html"}


class GeminiNotConfigured(RuntimeError):
    """GEMINI_API_KEY is missing."""


class GeminiError(RuntimeError):
    """The API rejected or failed the call. `status` is the HTTP status to relay."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def is_configured() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY"))


def model_name() -> str:
    return os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)


def embedding_model_name() -> str:
    return os.environ.get("GEMINI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)


def uses_vertex() -> bool:
    """Vertex AI express mode keys hit aiplatform.googleapis.com; AI Studio
    keys hit generativelanguage.googleapis.com. Same SDK, different flag."""
    flag = os.environ.get("GEMINI_VERTEX", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    return not os.environ.get("GEMINI_API_KEY", "").startswith("AIza")


def _client() -> genai.Client:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise GeminiNotConfigured("GEMINI_API_KEY must be configured")
    return genai.Client(
        vertexai=uses_vertex(), api_key=key, http_options=types.HttpOptions(timeout=600_000)
    )


def _translate(err: Exception) -> GeminiError:
    """Turn an SDK error into something the frontend can show."""
    if isinstance(err, errors.APIError):
        message = err.message or str(err)
        if err.code == 403 and "SERVICE_DISABLED" in str(err):
            return GeminiError(
                "The Gemini API is not enabled for this key's Google Cloud project. "
                "Enable it in the Google Cloud console and try again.",
                503,
            )
        if err.code in (401, 403):
            return GeminiError("The Gemini API key was rejected.", 503)
        if err.code == 429:
            return GeminiError("The AI is busy right now. Please try again in a moment.", 429)
        if err.code == 400:
            return GeminiError(f"The AI rejected the request: {message}", 502)
        return GeminiError(f"The AI service failed: {message}", 502)
    return GeminiError(f"The AI service failed: {err}", 502)


# -- extraction -----------------------------------------------------------

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PAGE_MARK = re.compile(r"<!--\s*page\s+(\d+)\s*-->", re.I)

EXTRACT_PROMPT = (
    "Transcribe this document into GitHub-flavoured Markdown, faithfully and completely. "
    "Rules:\n"
    "- Keep every heading, paragraph, list, table and caption, in reading order. Do not summarise.\n"
    "- Before each page's content insert a line exactly like `<!-- page N -->` with N starting at 1.\n"
    "- Write every equation and formula in LaTeX: inline as $...$ and displayed as $$...$$.\n"
    "- Tables become Markdown tables. Diagrams and figures become a one-line *[Figure: ...]* description.\n"
    "- Drop running headers, footers and page numbers.\n"
    "- Output the Markdown only: no preamble, no code fence around the whole document."
)


def _output_budget(pages: int) -> int:
    """The output ceiling for a read of this many pages."""
    if pages <= 1:
        return TOKENS_ONE_PAGE
    return min(TOKENS_MAX, TOKENS_PER_PAGE * pages)


# The same short passage eight or more times running: the model stuck in a loop.
_RUNAWAY = re.compile(r"(.{2,200}?)\1{7,}", re.S)


def _trim_runaway(markdown: str) -> str:
    """Cut a reply off where it starts repeating itself without end."""
    stuck = _RUNAWAY.search(markdown)
    if not stuck or not stuck.group(1).strip():
        return markdown
    return markdown[: stuck.start() + len(stuck.group(1))].rstrip()


def _transcribe(client: genai.Client, document: types.Part, max_output_tokens: int = TOKENS_MAX) -> tuple[str, bool]:
    """One document part -> (markdown, whether the reply was cut short)."""
    response = client.models.generate_content(
        model=model_name(),
        contents=[document, EXTRACT_PROMPT],
        # Thinking off: transcription needs no reasoning trace, and the
        # trace was most of the time an upload spent waiting on Gemini.
        config=types.GenerateContentConfig(
            temperature=0,
            max_output_tokens=max_output_tokens,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
        ),
    )
    markdown = (response.text or "").strip()
    # A fenced whole-document reply is a common slip; unwrap it.
    if markdown.startswith("```"):
        markdown = re.sub(r"^```[a-z]*\n|\n```$", "", markdown).strip()
    candidates = response.candidates or []
    finish = str(candidates[0].finish_reason) if candidates else ""
    return markdown, "MAX_TOKENS" in finish


def _busy(err: Exception) -> bool:
    return isinstance(err, errors.APIError) and err.code in (429, 503)


class _Throttle:
    """How many transcription calls may be in flight, shared by every upload.

    It starts at EXTRACT_PARALLEL. When the API refuses a call as over quota,
    everyone pauses and the number allowed is halved; each run of successes
    lets one more through again. So a long PDF is read as fast as the quota
    allows and no faster, instead of failing the moment it is refused.
    """

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._limit = EXTRACT_PARALLEL
        self._active = 0
        self._successes = 0
        self._pause = 0.0
        self._resume_at = 0.0

    def acquire(self, stop: threading.Event) -> None:
        with self._changed:
            while not stop.is_set():
                wait = self._resume_at - time.monotonic()
                if wait <= 0 and self._active < self._limit:
                    self._active += 1
                    return
                self._changed.wait(timeout=min(max(wait, 0.05), 1.0))
        raise _Stopped

    def release(self, refused: bool) -> float:
        """Give the slot back. Returns how long everyone now pauses, if refused."""
        with self._changed:
            self._active -= 1
            pause = 0.0
            if refused:
                self._limit = max(1, self._limit // 2)
                self._successes = 0
                # Calls refused together report together: only the first one
                # lengthens the pause.
                if time.monotonic() >= self._resume_at:
                    self._pause = min(EXTRACT_PAUSE_MAX_SECONDS, self._pause * 2 or EXTRACT_PAUSE_SECONDS)
                    self._resume_at = time.monotonic() + self._pause
                pause = max(self._resume_at - time.monotonic(), 0.0)
            else:
                self._pause = 0.0
                self._successes += 1
                if self._successes >= self._limit and self._limit < EXTRACT_PARALLEL:
                    self._limit += 1
                    self._successes = 0
            self._changed.notify_all()
            return pause


class _Stopped(Exception):
    """Another run of the same document failed for good; this one gives up too."""


_throttle = _Throttle()


def _transcribe_within_quota(
    client: genai.Client, batch: pdf_split.Batch, stop: threading.Event, deadline: float, on_wait=None
) -> tuple[str, bool]:
    """One call for one run of pages, waiting out the quota when it is refused."""
    document = types.Part.from_bytes(data=batch.data, mime_type="application/pdf")
    budget = _output_budget(batch.last - batch.first + 1)
    while True:
        _throttle.acquire(stop)
        try:
            markdown, partial = _transcribe(client, document, budget)
        except Exception as err:  # noqa: BLE001
            refused = _busy(err)
            pause = _throttle.release(refused)
            if not refused or time.monotonic() + pause > deadline:
                raise
            log.warning("pages %d-%d refused as over quota; pausing %.0fs", batch.first, batch.last, pause)
            if on_wait:
                on_wait()
            continue
        _throttle.release(False)
        return markdown, partial


def _number_pages(markdown: str, batch: pdf_split.Batch) -> str:
    """A run was numbered from 1; shift it to where it sits in the document."""
    offset = batch.first - 1
    markdown = _PAGE_MARK.sub(
        lambda m: f"<!-- page {min(int(m.group(1)) + offset, batch.last)} -->", markdown
    )
    if markdown and not _PAGE_MARK.match(markdown):
        markdown = f"<!-- page {batch.first} -->\n{markdown}"
    return markdown


def _transcribe_batch(
    client: genai.Client, batch: pdf_split.Batch, stop: threading.Event, deadline: float, on_wait=None
) -> tuple[str, bool]:
    """One run of pages, with its page markers counted from the whole document."""
    markdown, partial = _transcribe_within_quota(client, batch, stop, deadline, on_wait)
    if not partial:
        return _number_pages(markdown, batch), False

    if batch.first == batch.last:
        # One page that would not end: keep what it said before it got stuck.
        log.warning("page %d reached its output ceiling; trimmed", batch.first)
        return _number_pages(_trim_runaway(markdown), batch), True

    # Some page in this run would not end. Read them one at a time, so only
    # that page is cut short and the others are whole.
    log.warning("pages %d-%d reached their output ceiling; reading them one at a time", batch.first, batch.last)
    singles = [
        pdf_split.Batch(batch.first + page.first - 1, batch.first + page.last - 1, page.data)
        for page in pdf_split.split(batch.data, 1, INLINE_MAX_BYTES)
    ]
    # Side by side again; the throttle still decides how many are in flight.
    with ThreadPoolExecutor(max_workers=len(singles)) as pool:
        read = list(pool.map(lambda single: _transcribe_batch(client, single, stop, deadline, on_wait), singles))
    return "\n\n".join(text for text, _ in read if text), any(partial for _, partial in read)


def _extract_pdf_in_batches(
    client: genai.Client, batches: list[pdf_split.Batch], filename: str, on_progress
) -> dict:
    total = batches[-1].last
    parts: dict[int, tuple[str, bool]] = {}
    done_pages = 0
    stop = threading.Event()
    deadline = time.monotonic() + EXTRACT_PATIENCE_SECONDS

    def report(waiting: bool = False) -> None:
        if on_progress:
            on_progress(done_pages, total, waiting)

    report()
    with ThreadPoolExecutor(max_workers=min(EXTRACT_PARALLEL, len(batches))) as pool:
        futures = {
            pool.submit(_transcribe_batch, client, batch, stop, deadline, lambda: report(True)): batch
            for batch in batches
        }
        try:
            for future in as_completed(futures):
                batch = futures[future]
                parts[batch.first] = future.result()
                done_pages += batch.last - batch.first + 1
                report()
        except Exception:
            # One run failed for good: the rest are not worth waiting for.
            stop.set()
            for future in futures:
                future.cancel()
            raise

    ordered = [parts[batch.first] for batch in batches]
    markdown = "\n\n".join(text for text, _ in ordered if text)
    if not markdown:
        raise GeminiError("The AI returned no text for this document.", 502)
    return {
        "filename": filename,
        "markdown": markdown,
        "pages": total,
        "partial": any(partial for _, partial in ordered),
    }


def extract_document(data: bytes, mime_type: str, filename: str, on_progress=None) -> dict:
    """Document bytes -> {"filename", "markdown", "pages", "partial"}.

    Plain-text kinds are decoded directly. Everything else Gemini reads: a
    long PDF as runs of pages read side by side, anything else in one call.
    `on_progress(pages_read, pages, waiting)` is called as a long PDF's runs
    come back, with `waiting` true while the API is over quota and the read is
    paused.
    """
    if mime_type in TEXT_MIME_TYPES:
        text = data.decode("utf-8", errors="replace")
        return {"filename": filename, "markdown": text, "pages": 1, "partial": False}
    if mime_type not in DOCUMENT_MIME_TYPES:
        raise GeminiError(
            f"{mime_type or 'that file type'} is not supported. Upload a PDF, an image or a text file.", 415
        )

    client = _client()
    too_big_inline = len(data) > INLINE_MAX_BYTES
    # Known for a PDF pypdf can open; an image is one page.
    pages = 0 if mime_type == "application/pdf" else 1

    if mime_type == "application/pdf":
        try:
            pages = pdf_split.page_count(data)
            batches = (
                pdf_split.split(data, PAGES_PER_BATCH, INLINE_MAX_BYTES)
                if too_big_inline or pages > PAGES_PER_BATCH
                else []
            )
        except pdf_split.PdfSplitError as err:
            # A PDF pypdf cannot open may still be one Gemini can read whole.
            if too_big_inline and uses_vertex():
                raise GeminiError(str(err), 422) from err
            batches = []
        if len(batches) > 1 or (batches and too_big_inline):
            try:
                return _extract_pdf_in_batches(client, batches, filename, on_progress)
            except GeminiError:
                raise
            except Exception as err:  # noqa: BLE001 - every SDK failure maps to one error
                raise _translate(err) from err

    if too_big_inline and uses_vertex():
        # Vertex express mode has no Files API to stage a large upload through.
        raise GeminiError(
            f"Files over {INLINE_MAX_BYTES // (1024 * 1024)}MB are not supported yet. Try a smaller file.", 413
        )
    try:
        if too_big_inline:
            uploaded = client.files.upload(
                file=io.BytesIO(data), config=types.UploadFileConfig(mime_type=mime_type, display_name=filename)
            )
            document = types.Part.from_uri(file_uri=uploaded.uri, mime_type=mime_type)
        else:
            document = types.Part.from_bytes(data=data, mime_type=mime_type)
        markdown, partial = _transcribe(client, document, _output_budget(pages) if pages else TOKENS_MAX)
    except Exception as err:  # noqa: BLE001 - every SDK failure maps to one error
        raise _translate(err) from err
    if partial:
        markdown = _trim_runaway(markdown)

    if not markdown:
        raise GeminiError("The AI returned no text for this document.", 502)
    marks = [int(m) for m in _PAGE_MARK.findall(markdown)]
    return {
        "filename": filename,
        "markdown": markdown,
        "pages": max(marks) if marks else 1,
        "partial": partial,
    }


# -- deck synthesis -------------------------------------------------------


class DeckMCQ(BaseModel):
    week: Optional[int] = Field(default=None, description="Teaching week 1-13 this question belongs to, from the WEEKLY PLAN; null if unknown")
    q: str = Field(description="The question")
    o: list[str] = Field(description="Exactly four answer options")
    a: int = Field(description="Index (0-3) of the correct option")
    ex: str = Field(description="One-sentence explanation of the answer")


class DeckFlashcard(BaseModel):
    week: Optional[int] = Field(default=None, description="Teaching week 1-13 this card belongs to, from the WEEKLY PLAN; null if unknown")
    q: str = Field(
        description="The front: a short tutorial-style situation or 'when/how would you' prompt that needs one concept from the notes, "
        "e.g. 'A constraint has a positive shadow price. What does that tell you, and what would you check next?'"
    )
    a: str = Field(
        description="The back: the concept from the notes in one or two sentences, then 'Applied:' and the step a student takes with it in a problem"
    )


class DeckShortAnswer(BaseModel):
    week: Optional[int] = Field(default=None, description="Teaching week 1-13 this problem belongs to, from the WEEKLY PLAN; null if unknown")
    q: str = Field(
        description="A tutorial-style PROBLEM with a definite answer: a short calculation, a derivation step, or "
        "applying a rule to a given scenario, with the numbers or facts needed stated in the question. "
        "Never 'explain', 'describe' or 'discuss' a concept: that is what Protege teach-back is for."
    )
    keys: list[str] = Field(description="5-8 lowercase keywords or values a correct worked answer contains")
    model: str = Field(description="The worked answer: the steps and the final result, in 2-5 sentences")


class DeckTopic(BaseModel):
    t: str = Field(
        description="A short topic name of 3-8 words that a student would pick from a list, "
        "e.g. 'Shadow prices in linear programming'; not a full sentence"
    )
    week: Optional[int] = Field(default=None, description="Teaching week 1-13 it belongs to, from the WEEKLY PLAN; null if unknown")


class Deck(BaseModel):
    """Mirrors the frontend's Deck type (src/types.ts); topics are flattened on output."""

    mcq: list[DeckMCQ]
    fc: list[DeckFlashcard]
    sa: list[DeckShortAnswer]
    topics: list[DeckTopic] = Field(description="4-6 short topic names; for a document spanning several weeks, one or two per week")


SYNTH_PROMPT = (
    "You are Protege, a study-deck synthesiser for university students. Read the document and "
    "create study activities strictly from its SUBJECT MATTER: 12-15 multiple-choice questions with "
    "four options each, 8-10 flashcards, 2-3 worked problems (sa), and 4-6 short topic "
    "names (3-8 words each, the ideas a student would teach back).\n"
    "Vary which option is correct across the multiple-choice questions; do not favour any position.\n"
    "The options are shown to the student in a different order each time, so each must stand on its "
    "own: never write 'all of the above', 'none of the above' or 'both A and B', and never refer to "
    "an option by its letter or position, in the options or in the explanation. The explanation "
    "names the right answer by what it says.\n"
    "WORKED PROBLEMS (sa) have one right answer a marker can check: compute a value, carry out a "
    "step of a method on given data, or decide what a rule gives in a stated case. State every "
    "number the student needs. Do not set 'explain the concept' questions; the student explains "
    "concepts in a separate teach-back mode.\n"
    "FLASHCARDS are for applying, not reciting: each card pairs one concept from the notes with the "
    "way it is used in a problem. The front is a short situation or a 'when / how / what next' "
    "prompt in the style of the module's tutorials when examples are given; the back states the "
    "concept, then 'Applied:' and the move a student makes with it. Mix directions: some cards go "
    "situation -> concept, some concept -> what you do with it. No card should be answerable by "
    "quoting a definition alone.\n"
    "Write every mathematical expression in LaTeX, inline as $...$ (e.g. $2^{18}$, $4x_1 + 3x_2 \\le 240$), "
    "displayed as $$...$$ for a worked line; never write powers as 2^18 or x^2 in plain text, and no "
    "other markdown.\n"
    "Never ask about the running of the course: no questions on staff names or emails, office "
    "hours, where files are kept, textbooks, copyright, attendance, grading, assessment weights, "
    "dates or schedules. If a page is only logistics, skip it. If the whole document is logistics, "
    "return as few items as the real content supports, even zero."
)

# How hard the questions should be. The student picks; "medium" is the default.
DIFFICULTIES = {
    "easy": (
        "DIFFICULTY: easy. Test recall and recognition of the main definitions and facts. "
        "One idea per question, distractors clearly wrong to someone who read the material."
    ),
    "medium": (
        "DIFFICULTY: medium. Test understanding: ask the student to apply a concept, compare two "
        "ideas, or interpret a short scenario. Distractors should be plausible misconceptions."
    ),
    "hard": (
        "DIFFICULTY: hard. Test analysis and application under exam conditions: multi-step "
        "reasoning, numerical working where the material has it, edge cases and 'which statement is "
        "false' forms. Distractors must be subtle; explanations must show the reasoning."
    ),
}
DEFAULT_DIFFICULTY = "medium"

# One deck (12-15 questions) is written from about this much text. A longer
# document is cut into sections of this size and gets a deck for each, so the
# questions cover all of it and their number grows with its length.
SYNTH_MAX_CHARS = 60_000
# The most sections one document is cut into; past that the sections grow
# instead, so a very long document still gets this many decks' worth.
SYNTH_MAX_PARTS = 6
# The most sections when notes are cut by week: every week gets at least one.
SYNTH_MAX_WEEK_PARTS = 8
# Decks being written at once for one document.
SYNTH_PARALLEL = 3
# A section refused because the API is over quota is tried again after these
# waits. Short, because the browser is holding a request open for the answer.
SYNTH_RETRY_WAITS = (10.0, 20.0)
# Topic names kept from each section of a document cut into several.
SYNTH_TOPICS_PER_PART = 4
# A full deck is ~5-6k tokens now that it carries 12-15 questions; the cap
# stops a run-on reply costing a minute while leaving room for a long deck,
# which cut short is not valid JSON and fails the whole upload.
SYNTH_MAX_OUTPUT_TOKENS = 16384


def _examples_brief(examples: list[dict]) -> str:
    """Real questions from the module's tutorials and past papers, as templates.

    examples: [{"title": upload name, "week": int|None, "text": excerpt}]. The
    deck should ask simpler versions of these on the document's content, so a
    student who can do the deck is ready for the tutorial.
    """
    if not examples:
        return ""
    lines = [
        "EXAMPLE QUESTIONS FROM THIS MODULE'S TUTORIALS AND PAST PAPERS. Use them as templates: "
        "write questions of the same kind on the DOCUMENT's content, but one step easier (fewer "
        "parts, simpler numbers, one concept at a time), so a student who can do this deck is ready "
        "to attempt the real tutorial. For flashcards, take the situations these questions set up and "
        "ask which idea from the notes unlocks them and what the first step is. Do not copy them, and "
        "do not ask about material the document does not cover."
    ]
    for ex in examples:
        week = f" (week {ex['week']})" if ex.get("week") else ""
        lines.append(f"--- {ex.get('title') or 'tutorial'}{week} ---\n{ex['text']}")
    return "\n".join(lines)


def _style_brief(question_types: list[str] | None, question_trends: list[str] | None) -> str:
    """What the module's tutorials and past papers ask, so the deck matches.

    Read off those uploads by analyse_upload (question_types, question_trends).
    Empty when the module has none yet, and then the prompt says nothing.
    """
    types = [t for t in (question_types or []) if t]
    trends = [t for t in (question_trends or []) if t]
    if not types and not trends:
        return ""
    lines = ["QUESTION STYLE: match how this module's own tutorials and past papers test the material."]
    if types:
        lines.append("Kinds of question they ask: " + ", ".join(dict.fromkeys(types)) + ".")
    if trends:
        lines.append("Patterns in them: " + " ".join(trends))
    lines.append(
        "Set the MCQs and short answers in those forms where the document supports it (for example "
        "numerical working if they ask for calculations, derivation steps if they ask for derivations)."
    )
    return "\n".join(lines)


def _plan_brief(weeks: list[dict] | None, week_from: int | None, week_to: int | None) -> str:
    """The module's weekly plan, so every item can be tagged with its week."""
    lines = [
        f"Week {w['teaching_week']}: {w.get('lecture_topic') or '-'}"
        + (f" / tutorial: {w['tutorial_topic']}" if w.get("tutorial_topic") else "")
        for w in weeks or []
        if w.get("lecture_topic") or w.get("tutorial_topic")
    ]
    span = ""
    if week_from and week_to and week_to > week_from:
        span = f"This document covers weeks {week_from} to {week_to}; spread the items across those weeks by topic. "
    elif week_from:
        span = f"This document is week {week_from}'s material unless its content clearly says otherwise. "
    if not lines and not span:
        return ""
    plan = "\n".join(lines) if lines else "(no plan yet: use the document's own week numbers if it has them)"
    return (
        "WEEKLY PLAN (tag every question, card, problem and topic with the week it belongs to; null only if you "
        "truly cannot tell):\n" + plan + "\n" + span
    )


class WeekSpan(BaseModel):
    week: Optional[int] = Field(description="Teaching week from the WEEKLY PLAN these pages are the material for; null for pages that belong to no week")
    first_page: int = Field(description="First page of the run")
    last_page: int = Field(description="Last page of the run")


class WeekSpans(BaseModel):
    spans: list[WeekSpan]


WEEK_MAP_PROMPT = (
    "You are dividing a university student's lecture notes into the teaching weeks of their course.\n"
    "Below are the module's WEEKLY PLAN and the opening words of every page of the notes, in order. "
    "Match the pages to the weeks by topic and return consecutive runs of pages, in page order, each "
    "with the week whose lecture topic it teaches. Rules:\n"
    "- Notes follow the plan in order, so a later page never belongs to an earlier week than a page before it.\n"
    "- A title, contents or recap page belongs to the run of the week it introduces.\n"
    "- Only use weeks from the plan. Leave out weeks the notes do not cover.\n"
    "- Use week null only for pages that teach no week's topic at all (e.g. module admin).\n"
    "- Every page is in exactly one run, and the runs together cover every page listed."
)
# How much of each page the mapping call sees, and the most it sees in all.
WEEK_MAP_PAGE_CHARS = 200
WEEK_MAP_MAX_CHARS = 200_000


def _pages(text: str) -> list[tuple[int, str]]:
    """The markdown as (page number, page text), in order; [] if it has no page markers."""
    marks = list(_PAGE_MARK.finditer(text))
    return [
        (int(mark.group(1)), text[mark.end() : marks[i + 1].start() if i + 1 < len(marks) else len(text)].strip())
        for i, mark in enumerate(marks)
    ]


def _plan_weeks(weeks: list[dict] | None) -> dict[int, str]:
    """Teaching week -> its topics, for the weeks of the plan that have one."""
    out = {}
    for w in weeks or []:
        topic = " / tutorial: ".join(t for t in (w.get("lecture_topic"), w.get("tutorial_topic")) if t)
        if topic and isinstance(w.get("teaching_week"), int):
            out[w["teaching_week"]] = topic
    return out


def map_pages_to_weeks(text: str, weeks: list[dict] | None) -> list[dict]:
    """Lecture notes -> [{week, first, last}], consecutive runs of pages that
    cover every page, each matched to a week of the plan by its topic.

    [] when there is nothing to match: no plan topics, or no page markers. The
    runs are made consistent in code (in order, no gaps, no overlap, only the
    plan's weeks) whatever the model returns.
    """
    plan = _plan_weeks(weeks)
    pages = _pages(text)
    if not plan or len(pages) < 2:
        return []
    per_page = max(40, min(WEEK_MAP_PAGE_CHARS, WEEK_MAP_MAX_CHARS // len(pages)))
    digest = "\n".join(f"p{n}: " + re.sub(r"\s+", " ", body)[:per_page] for n, body in pages)
    plan_lines = "\n".join(f"Week {week}: {topic}" for week, topic in sorted(plan.items()))
    client = _client()
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=[WEEK_MAP_PROMPT, "WEEKLY PLAN:\n" + plan_lines, "PAGES:\n" + digest],
            config=types.GenerateContentConfig(
                temperature=0,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=WeekSpans,
            ),
        )
        spans = WeekSpans.model_validate_json(response.text or "").spans
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    return _tidy_spans(spans, [n for n, _ in pages], set(plan))


def _tidy_spans(spans: list[WeekSpan], page_numbers: list[int], plan_weeks: set[int]) -> list[dict]:
    """Runs that start at the first page, meet end to end, stop at the last
    page and name only weeks of the plan, merged where neighbours share a week."""
    first_page, last_page = page_numbers[0], page_numbers[-1]
    starts: list[tuple[int, int | None]] = []
    for span in sorted(spans, key=lambda s: s.first_page):
        start = min(max(span.first_page, first_page), last_page)
        week = span.week if span.week in plan_weeks else None
        if starts and start <= starts[-1][0]:
            continue
        starts.append((start, week))
    if not starts:
        return []
    starts[0] = (first_page, starts[0][1])
    runs: list[dict] = []
    for i, (start, week) in enumerate(starts):
        end = starts[i + 1][0] - 1 if i + 1 < len(starts) else last_page
        if runs and (week is None or runs[-1]["week"] == week):
            runs[-1]["last"] = end  # a run of no week joins the one before it
        else:
            runs.append({"week": week, "first": start, "last": end})
    # Pages before the first week's run belong to it too.
    if runs[0]["week"] is None and len(runs) > 1:
        runs[1]["first"] = runs[0]["first"]
        runs.pop(0)
    return [run for run in runs if run["week"] is not None]


def _text_of_pages(text: str, first: int, last: int) -> str:
    return "\n\n".join(f"<!-- page {n} -->\n{body}" for n, body in _pages(text) if first <= n <= last)


def synthesise_deck(
    text: str,
    difficulty: str = DEFAULT_DIFFICULTY,
    question_types: list[str] | None = None,
    question_trends: list[str] | None = None,
    examples: list[dict] | None = None,
    weeks: list[dict] | None = None,
    week_from: int | None = None,
    week_to: int | None = None,
) -> dict:
    """Document text -> deck dict shaped like the frontend's Deck type.

    difficulty is one of DIFFICULTIES; question_types / question_trends come
    from the module's tutorials and past papers and steer the question forms;
    examples are excerpts of those uploads, used as templates (_examples_brief).
    """
    client = _client()
    brief = DIFFICULTIES.get(difficulty, DIFFICULTIES[DEFAULT_DIFFICULTY])
    style = _style_brief(question_types, question_trends)
    instructions = [SYNTH_PROMPT, brief]
    if style:
        instructions.append(style)
    templates = _examples_brief(examples or [])
    if templates:
        instructions.append(templates)
    # Notes that span several weeks are cut at the weeks the plan gives them
    # (map_pages_to_weeks), so each week's questions come from that week's
    # pages and every week gets its share. One week's material, or notes that
    # cannot be matched, are cut by length instead.
    spans: list[dict] = []
    if not (week_from and not week_to):
        try:
            spans = map_pages_to_weeks(text, weeks)
        except GeminiError as err:
            log.warning("could not match these notes to their weeks: %s", err)

    sections: list[tuple[list[str], str, int | None]] = []
    if spans:
        by_week = [(span["week"], _text_of_pages(text, span["first"], span["last"])) for span in spans]
        counts = _sections_per_week([len(t) for _, t in by_week])
        for (week, week_text), count in zip(by_week, counts):
            brief = _plan_brief(weeks, week, None)
            for part in _deck_sections(week_text, count):
                sections.append(([*instructions, brief], part, week))
    else:
        plan = _plan_brief(weeks, week_from, week_to)
        brief = [*instructions, plan] if plan else instructions
        sections = [(brief, part, None) for part in _deck_sections(text)]

    if len(sections) == 1:
        decks = [{**_synthesise_section(client, sections[0][0], sections[0][1]), "week": sections[0][2]}]
    else:
        decks = _synthesise_sections(client, sections)

    out: dict = {"mcq": [], "fc": [], "sa": [], "topics": [], "topic_weeks": []}
    seen: dict[str, set[str]] = {"mcq": set(), "fc": set(), "sa": set(), "topics": set()}

    def fresh(kind: str, wording: str) -> bool:
        """Sections overlap in subject, so the same question can come back twice."""
        key = re.sub(r"\W+", " ", wording).strip().lower()
        if not key or key in seen[kind]:
            return False
        seen[kind].add(key)
        return True

    for deck in decks:
        if deck.get("week"):
            # Written from that week's pages alone, so that is its week.
            for key in ("mcq", "fc", "sa"):
                for item in deck[key]:
                    item["week"] = deck["week"]
            deck["topic_weeks"] = [deck["week"]] * len(deck["topics"])
        for key in ("mcq", "fc", "sa"):
            out[key].extend(item for item in deck[key] if fresh(key, item["q"]))
        kept = [i for i, topic in enumerate(deck["topics"]) if fresh("topics", topic)]
        if len(decks) > 1:
            kept = kept[:SYNTH_TOPICS_PER_PART]
        out["topics"].extend(deck["topics"][i] for i in kept)
        out["topic_weeks"].extend(deck["topic_weeks"][i] for i in kept)
    out["difficulty"] = difficulty if difficulty in DIFFICULTIES else DEFAULT_DIFFICULTY
    out["week_spans"] = spans
    return out


def _sections_per_week(lengths: list[int]) -> list[int]:
    """How many decks each week's pages get: one per SYNTH_MAX_CHARS, at least
    one each, and no more than SYNTH_MAX_WEEK_PARTS in all, past which the
    sections grow instead."""
    size = SYNTH_MAX_CHARS
    while True:
        counts = [max(1, -(-length // size)) for length in lengths]
        if sum(counts) <= max(SYNTH_MAX_WEEK_PARTS, len(lengths)):
            return counts
        size = int(size * 1.25)


def _deck_sections(text: str, count: int | None = None) -> list[str]:
    """The document as `count` sections (by default one per SYNTH_MAX_CHARS,
    at most SYNTH_MAX_PARTS) to write a deck from, cut at page breaks."""
    if count is None:
        count = min(SYNTH_MAX_PARTS, -(-len(text) // SYNTH_MAX_CHARS))
    if count <= 1:
        return [text]
    # Where a section may end: before a page marker, else before any line.
    breaks = [m.start() for m in _PAGE_MARK.finditer(text)] or [m.end() for m in re.finditer(r"\n", text)]
    cuts = [0]
    for part in range(1, count):
        target = len(text) * part // count
        nearest = min(breaks, key=lambda at: abs(at - target), default=target)
        # A break far from where the cut belongs (one enormous page) is no use.
        cut = nearest if abs(nearest - target) < SYNTH_MAX_CHARS // 2 else target
        if cut > cuts[-1]:
            cuts.append(cut)
    cuts.append(len(text))
    return [section for section in (text[a:b].strip() for a, b in zip(cuts, cuts[1:])) if section]


def _synthesise_sections(client: genai.Client, sections: list[tuple[list[str], str, int | None]]) -> list[dict]:
    """A deck for each (instructions, text, week) section, side by side, in
    order. A section that fails is left out so long as another succeeds: most
    of a long document's questions are worth more than none of them."""

    def one(section: tuple[list[str], str, int | None]) -> dict:
        instructions, part, week = section
        for wait in (*SYNTH_RETRY_WAITS, None):
            try:
                return {**_synthesise_section(client, instructions, part), "week": week}
            except GeminiError as err:
                if err.status != 429 or wait is None:
                    raise
                time.sleep(wait)
        raise AssertionError("unreachable")

    decks: list[dict] = []
    failure: Exception | None = None
    with ThreadPoolExecutor(max_workers=min(SYNTH_PARALLEL, len(sections))) as pool:
        for future in [pool.submit(one, section) for section in sections]:
            try:
                decks.append(future.result())
            except Exception as err:  # noqa: BLE001
                log.warning("one section of a deck could not be written: %s", err)
                failure = err
    if not decks:
        raise failure or GeminiError("The AI returned an empty reply.", 502)
    return decks


def _synthesise_section(client: genai.Client, instructions: list[str], text: str) -> dict:
    """One deck from one section of the document."""
    contents = [*instructions, "DOCUMENT:\n" + text]
    # Two tries: the model occasionally runs on inside a JSON string until it
    # hits the output cap, which fails validation. Thinking is off because a
    # deck needs no reasoning trace and the trace is what tends to leak; the
    # retry runs colder.
    deck = None
    last_error: Exception | None = None
    for attempt, temperature in enumerate((0.3, 0.0)):
        try:
            response = client.models.generate_content(
                model=model_name(),
                contents=contents,
                config=types.GenerateContentConfig(
                    temperature=temperature,
                    max_output_tokens=SYNTH_MAX_OUTPUT_TOKENS,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                    response_mime_type="application/json",
                    response_schema=Deck,
                ),
            )
            deck = Deck.model_validate_json(response.text or "")
            break
        except Exception as err:  # noqa: BLE001
            last_error = err
            if isinstance(err, errors.APIError) or attempt == 1:
                raise _translate(err) from err
    if deck is None:
        raise _translate(last_error or RuntimeError("no deck"))

    # Belt and braces on the answer index: the schema cannot express "< len(o)".
    # Then shuffle the options: left alone, the model puts the right answer in
    # the second or third slot nearly every time.
    for q in deck.mcq:
        if not 0 <= q.a < len(q.o):
            q.a = 0
        q.o, q.a = shuffle_options(q.o, q.a, random)
    out = deck.model_dump()
    valid = lambda w: w if isinstance(w, int) and 1 <= w <= 13 else None  # noqa: E731
    for key in ("mcq", "fc", "sa"):
        for item in out[key]:
            item["week"] = valid(item.get("week"))
    # Topics name what the deck teaches; a logistics line is not a topic. The
    # frontend's Deck keeps topics as strings, with their weeks alongside.
    kept = [t for t in out["topics"] if t["t"].strip() and not _is_admin_outcome(t["t"])]
    out["topics"] = [t["t"].strip() for t in kept]
    out["topic_weeks"] = [valid(t.get("week")) for t in kept]
    return out


# -- course plan extraction -----------------------------------------------
#
# A course outline states what each teaching week covers and when the
# assessments fall. That is the whiteboard's "Table 2" plus the assessment
# schedule, and it is what the study planner schedules around.
#
# Everything here is a suggestion the student confirms (module_weeks.confirmed,
# assessments.confirmed), so the prompt is told to leave a field out rather
# than guess it. A wrong date the student has to notice is worse than a blank
# one they are asked to fill.


class PlanWeek(BaseModel):
    teaching_week: int = Field(description="The teaching week number, 1 to 13")
    lecture_topic: str = Field(default="", description="What the lecture covers that week, empty if the outline does not say")
    tutorial_topic: str = Field(default="", description="What the tutorial covers that week, empty if the outline does not say")


class PlanAssessment(BaseModel):
    name: str = Field(description="What the outline calls it, e.g. 'Quiz 1', 'Midterm Exam'")
    kind: str = Field(description="One of: quiz, midterm, final, assignment, project, tutorial, other")
    teaching_week: Optional[int] = Field(default=None, description="Teaching week 1-13 it falls in, null if the outline does not say")
    due_date: Optional[str] = Field(default=None, description="ISO date YYYY-MM-DD, ONLY if the outline states a calendar date. Null otherwise.")
    weight_percent: Optional[float] = Field(default=None, description="Percentage of the final grade, null if not stated")
    format: Optional[str] = Field(
        default=None,
        description="How it is run and graded, in one short line: question types, open/closed book, duration, "
        "individual or group, rubric. Null if the document does not say.",
    )


class CoursePlan(BaseModel):
    """The weekly plan and assessment schedule read off a course outline."""

    module_code: str = Field(default="", description="The module code, e.g. CE2003, empty if not stated")
    weeks: list[PlanWeek] = Field(description="One entry per teaching week the outline describes")
    assessments: list[PlanAssessment] = Field(description="Every assessment the outline lists")
    outcomes: list[str] = Field(description="The learning outcomes, verbatim where possible, 0-15 items")


PLAN_PROMPT = (
    "You are reading a university course outline to build a student's study plan.\n"
    "Extract three things, strictly from the document:\n"
    "1. weeks: what each teaching week covers. Use the outline's own week numbers, 1-13. "
    "A semester has a recess week that is not a teaching week; do not renumber around it, and do "
    "not invent weeks the outline does not describe.\n"
    "2. assessments: every quiz, assignment, project, midterm and final it lists, with the weight "
    "if stated and, in format, how it is run and graded (question types, open or closed book, "
    "duration, group or individual, rubric) when the outline says.\n"
    "3. outcomes: the subject's learning outcomes. If the outline has a 'Learning Outcomes' or "
    "'Objectives' section, quote it as closely as you can. Otherwise write one outcome per major "
    "topic in the weekly schedule, in the form 'Explain/Apply/Derive/Analyse <the concept>'. An "
    "outcome is always about the SUBJECT MATTER a student will be able to do something with. Never "
    "include administrative or logistical lines: nothing about course staff, contact hours, where "
    "materials are found (NTULearn, slides, manuals), copyright, attendance, grading policy, "
    "lab preparation steps, or what the course 'covers'. Leave the list empty rather than pad it.\n\n"
    "Leave a field empty or null rather than guessing. In particular, only give due_date when the "
    "outline states an actual calendar date; a week number alone is not a date. The student will "
    "confirm everything you return, so a blank they fill in is better than a wrong value they miss."
)

PLAN_MAX_CHARS = 60_000


def plan_prompt_version() -> str:
    """A short fingerprint of the outline prompt and the model reading it,
    stored on each extracted outcome so accuracy can be compared before and
    after a change (outcome_accuracy.py). Derived, so nobody has to remember
    to bump it: edit PLAN_PROMPT or switch GEMINI_MODEL and it changes."""
    digest = hashlib.sha1(f"{model_name()}\n{PLAN_PROMPT}".encode("utf-8")).hexdigest()[:8]
    return f"{model_name()}:{digest}"


# The assessment_kind enum in 20260923000000_course_plan.sql.
ASSESSMENT_KINDS = {"quiz", "midterm", "final", "assignment", "project", "tutorial", "other"}


def extract_course_plan(text: str) -> dict:
    """Course outline text -> {module_code, weeks, assessments, outcomes}."""
    client = _client()
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=[PLAN_PROMPT, "COURSE OUTLINE:\n" + text[:PLAN_MAX_CHARS]],
            config=types.GenerateContentConfig(
                temperature=0,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=CoursePlan,
            ),
        )
        plan = CoursePlan.model_validate_json(response.text or "")
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err

    # The schema cannot express these bounds, and every value below becomes a
    # row with a check constraint on it.
    weeks = []
    seen_weeks = set()
    for week in plan.weeks:
        if not 1 <= week.teaching_week <= 13 or week.teaching_week in seen_weeks:
            continue
        seen_weeks.add(week.teaching_week)
        weeks.append(week)
    plan.weeks = sorted(weeks, key=lambda w: w.teaching_week)

    assessments = []
    for item in plan.assessments:
        if not item.name.strip():
            continue
        item.kind = item.kind.strip().lower()
        if item.kind not in ASSESSMENT_KINDS:
            item.kind = "other"
        if item.teaching_week is not None and not 1 <= item.teaching_week <= 13:
            item.teaching_week = None
        if item.weight_percent is not None and not 0 <= item.weight_percent <= 100:
            item.weight_percent = None
        if item.due_date and not _ISO_DATE.match(item.due_date):
            item.due_date = None
        assessments.append(item)
    plan.assessments = assessments
    plan.outcomes = [o.strip() for o in plan.outcomes if o.strip() and not _is_admin_outcome(o)][:15]
    return plan.model_dump()


# Lines an outline reader sometimes returns as "outcomes" that are about the
# running of the course rather than its subject. Matched case-insensitively.
_ADMIN_OUTCOME = re.compile(
    r"\b(ntulearn|lms|course\s+materials?|lecture\s+slides?|lab(oratory)?\s+manuals?|briefing\s+notes?|"
    r"copyright|personnel|lecturer|instructor|professor|teaching\s+(team|staff|assistant)|office\s+hours?|"
    r"attendance|participation|grading|weighting|continuous\s+assessments?|course\s+(structure|schedule|outline|resources?|expectations?)|"
    r"weekly\s+(class|lecture)\s+activities|preparation\s+steps|topics\s+covered|e-?mail|consultation)\b",
    re.I,
)


def _is_admin_outcome(text: str) -> bool:
    return bool(_ADMIN_OUTCOME.search(text))


# -- upload analysis --------------------------------------------------------
#
# Every other upload gets a short summary and a teaching week, and tutorials
# and past papers also say what their questions look like, so quizzes can be
# set in the same style (the whiteboard's "Table 1b"). The week is matched
# against the plan's weekly topics when there is one.


class UploadAnalysis(BaseModel):
    teaching_week: Optional[int] = Field(
        default=None,
        description="The first teaching week 1-13 whose material this covers. Null only if unclear.",
    )
    teaching_week_to: Optional[int] = Field(
        default=None,
        description="The last teaching week covered when the document spans several weeks (e.g. a tutorial set for weeks 1-7); null for a single week.",
    )
    summary: str = Field(description="2-4 sentences on what the document covers, for a student skimming their materials")
    question_types: list[str] = Field(
        default_factory=list,
        description="Tutorials and past papers only: 1-6 short labels for the kinds of question asked, "
        "e.g. 'multiple choice', 'numerical calculation', 'derivation', 'short answer', 'essay'. Empty for lecture notes.",
    )
    question_trends: str = Field(
        default="",
        description="Tutorials and past papers only: 1-3 sentences on patterns in the questions: which topics recur, "
        "how marks are weighted, what style of answer is expected. Empty for lecture notes.",
    )
    assessments: list[PlanAssessment] = Field(
        default_factory=list,
        description="Assessments this document announces (a first lecture often lists the quizzes, midterm, "
        "project and final with weights and dates). Empty unless the document itself states them.",
    )


ANALYSE_PROMPT = (
    "You are reading one of a university student's course materials to file it in their study plan.\n"
    "Return, strictly from the document:\n"
    "- teaching_week and teaching_week_to: the first and last weeks whose material it covers. If the "
    "filename names a week or a range, use it. Otherwise match the document to the WEEKLY PLAN below when "
    "one is given. A single-week document has teaching_week_to null; a set spanning weeks 1-7 has 1 and 7; "
    "a whole-course paper such as a final has 1 and the last week. Null only when you cannot tell.\n"
    "- summary: what it covers, in 2-4 plain sentences.\n"
    "- question_types and question_trends: only for tutorials and past papers; leave them empty for lecture notes.\n"
    "- assessments: only if the document itself announces the module's assessments (a first lecture or briefing "
    "often does): each with its name, kind, week, calendar date ONLY if stated, weight, and format (how it is run "
    "and graded). Otherwise an empty list. Never invent an assessment."
)

ANALYSE_MAX_CHARS = 60_000

_CONTENT_LABELS = {
    "lecture_notes": "lecture notes",
    "tutorial": "a tutorial sheet",
    "quiz": "a past quiz paper",
    "midterm": "a past midterm paper",
    "final": "a past final exam paper",
}


def analyse_upload(text: str, content_type: str, filename: str, weeks: list[dict] | None = None) -> dict:
    """Upload text -> {teaching_week, summary, question_types, question_trends}.

    `weeks` is the module's plan ({teaching_week, lecture_topic, tutorial_topic}
    rows), which lets a "Lecture 4" with no week in its name be placed.
    """
    plan_lines = [
        f"Week {w['teaching_week']}: lecture: {w.get('lecture_topic') or '-'}; tutorial: {w.get('tutorial_topic') or '-'}"
        for w in weeks or []
        if w.get("lecture_topic") or w.get("tutorial_topic")
    ]
    header = (
        f"FILENAME: {filename}\n"
        f"THIS IS: {_CONTENT_LABELS.get(content_type, content_type)}\n"
        "WEEKLY PLAN:\n" + ("\n".join(plan_lines) if plan_lines else "(none yet)")
    )
    client = _client()
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=[ANALYSE_PROMPT, header, "DOCUMENT:\n" + text[:ANALYSE_MAX_CHARS]],
            config=types.GenerateContentConfig(
                temperature=0,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=UploadAnalysis,
            ),
        )
        analysis = UploadAnalysis.model_validate_json(response.text or "")
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err

    # The schema cannot express the range, and week_number has a check constraint.
    if analysis.teaching_week is not None and not 1 <= analysis.teaching_week <= 13:
        analysis.teaching_week = None
    if analysis.teaching_week_to is not None and (
        not 1 <= analysis.teaching_week_to <= 13 or analysis.teaching_week is None or analysis.teaching_week_to <= analysis.teaching_week
    ):
        analysis.teaching_week_to = None
    if content_type == "lecture_notes":
        analysis.question_types, analysis.question_trends = [], ""
    cleaned = []
    for item in analysis.assessments:
        if not item.name.strip():
            continue
        item.kind = item.kind.strip().lower() if item.kind.strip().lower() in ASSESSMENT_KINDS else "other"
        if item.teaching_week is not None and not 1 <= item.teaching_week <= 13:
            item.teaching_week = None
        if item.weight_percent is not None and not 0 <= item.weight_percent <= 100:
            item.weight_percent = None
        if item.due_date and not _ISO_DATE.match(item.due_date):
            item.due_date = None
        cleaned.append(item)
    analysis.assessments = cleaned
    return analysis.model_dump()


# -- academic calendar ----------------------------------------------------


def _document_part(client: genai.Client, data: bytes, mime_type: str, filename: str) -> types.Part:
    """The file as a request part: inline when small, via the Files API when not."""
    if len(data) > INLINE_MAX_BYTES and uses_vertex():
        # Vertex express mode has no Files API to stage a large upload through.
        raise GeminiError(
            f"Files over {INLINE_MAX_BYTES // (1024 * 1024)}MB are not supported yet. Try a smaller PDF.", 413
        )
    if len(data) > INLINE_MAX_BYTES:
        uploaded = client.files.upload(
            file=io.BytesIO(data), config=types.UploadFileConfig(mime_type=mime_type, display_name=filename)
        )
        return types.Part.from_uri(file_uri=uploaded.uri, mime_type=mime_type)
    return types.Part.from_bytes(data=data, mime_type=mime_type)


class CalendarPeriod(BaseModel):
    label: str = Field(description="The period as the calendar names it, e.g. 'Teaching Weeks 1-7', 'Recess Week'")
    week_type: str = Field(description="One of: orientation, teaching, recess, revision, exam, vacation")
    first_teaching_week: Optional[int] = Field(
        default=None, description="For teaching weeks: the first week number in this period (0 if the calendar has a Week 0). Null otherwise."
    )
    last_teaching_week: Optional[int] = Field(
        default=None, description="For teaching weeks: the last week number in this period. Null otherwise."
    )
    start_date: str = Field(description="First day of the period, ISO YYYY-MM-DD")
    end_date: str = Field(description="Last day of the period, ISO YYYY-MM-DD")


class CalendarSemester(BaseModel):
    name: str = Field(description="e.g. 'Semester 1', 'Semester 2', 'Special Term I'")
    periods: list[CalendarPeriod] = Field(description="Every period of the semester, in date order")


class CalendarHoliday(BaseModel):
    name: str = Field(description="e.g. 'Deepavali'")
    date: str = Field(description="ISO YYYY-MM-DD; one entry per day for a multi-day holiday")


class AcademicCalendar(BaseModel):
    """A university's academic calendar, as periods per semester."""

    institution: str = Field(default="NTU", description="The university, e.g. 'NTU'")
    academic_year: str = Field(description="e.g. '2026/2027'")
    semesters: list[CalendarSemester]
    holidays: list[CalendarHoliday] = Field(default_factory=list, description="Public holidays the calendar lists")


# Plenty for a calendar sent as text; a PDF goes to the model as the file itself.
CALENDAR_MAX_CHARS = 60_000

CALENDAR_PROMPT = (
    "You are reading a university's official academic calendar. Transcribe it, do not interpret it.\n"
    "For each semester (and special term) list its periods exactly as the calendar states them, "
    "with the calendar's own dates: orientation, teaching weeks, recess week, revision or study "
    "week, examinations, and vacation. Keep a period as one entry when the calendar gives it as a "
    "range ('Teaching Weeks 1-7: 10 Aug - 27 Sep' is ONE period with first_teaching_week 1 and "
    "last_teaching_week 7); do not split it into weeks yourself.\n"
    "If the calendar numbers a week before Week 1 as 'Week 0', give it week_type orientation and "
    "first_teaching_week 0.\n"
    "Write every date as YYYY-MM-DD, working out the year from the academic year (a semester that "
    "starts in August runs into the next calendar year by January). Also list the public holidays.\n"
    "Leave out anything the calendar does not state."
)


def extract_academic_calendar(data: bytes, mime_type: str, filename: str) -> dict:
    """An academic calendar file -> {institution, academic_year, semesters: [{name, periods}], holidays}.

    The file itself goes to the model, not its markdown: academic calendars
    are tables, and the layout is what says which dates belong to which week.
    Splitting periods into weeks is academic_calendar.expand_periods' job.
    """
    if mime_type not in DOCUMENT_MIME_TYPES:
        raise GeminiError(
            f"{mime_type or 'that file type'} is not supported. Upload the calendar as a PDF, an image or text.", 415
        )
    client = _client()
    try:
        if mime_type in TEXT_MIME_TYPES:
            document = "ACADEMIC CALENDAR:\n" + data.decode("utf-8", errors="replace")[:CALENDAR_MAX_CHARS]
        else:
            document = _document_part(client, data, mime_type, filename)
        response = client.models.generate_content(
            model=model_name(),
            contents=[document, CALENDAR_PROMPT],
            config=types.GenerateContentConfig(
                temperature=0,
                response_mime_type="application/json",
                response_schema=AcademicCalendar,
            ),
        )
        calendar = AcademicCalendar.model_validate_json(response.text or "")
    except GeminiError:
        raise
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    return calendar.model_dump()


# -- class timetable (NTU STARS) --------------------------------------------


class TimetableClass(BaseModel):
    course_code: str = Field(description="e.g. 'SC2001'")
    course_title: str = Field(default="", description="e.g. 'Algorithm Design & Analysis'; empty if not shown")
    class_type: str = Field(description="As STARS writes it: LEC, TUT, LAB, SEM, or what the page shows")
    group: str = Field(default="", description="The class group, e.g. 'T05'; empty if not shown")
    day: str = Field(description="MON, TUE, WED, THU, FRI, SAT or SUN")
    start_time: str = Field(description="24-hour HH:MM, e.g. '08:30'")
    end_time: str = Field(description="24-hour HH:MM, e.g. '10:20'")
    venue: str = Field(default="", description="e.g. 'LT2A'; empty if not shown or online")
    weeks: list[int] = Field(
        default_factory=list,
        description="Every teaching week (1-13) the class runs, from the remark: 'Teaching Wk2-13' is 2..13, "
        "'Teaching Wk1,3,5,7,9,11,13' is those weeks. Empty when no weeks are given.",
    )


class Timetable(BaseModel):
    classes: list[TimetableClass]


TIMETABLE_MAX_CHARS = 30_000

TIMETABLE_PROMPT = (
    "You are reading a student's class timetable from NTU's STARS: either the 'Check/Print Courses "
    "Registered' table, or the weekly timetable grid. Transcribe it, do not interpret it.\n"
    "List one entry per class meeting per week: a course with a lecture on Monday and Thursday and a "
    "tutorial on Wednesday is three entries. In the table, a course's later rows often leave the course "
    "code blank; they still belong to the course above. In the grid, read each block's course code, class "
    "type, group and venue from its text, and its day and time from its position.\n"
    "Write times as 24-hour HH:MM ('0830-1020' is 08:30 to 10:20). Expand the remark's teaching weeks into "
    "a list of numbers; leave weeks empty when the timetable does not say. Skip rows with no day or time "
    "(online or unscheduled classes). Leave out anything the timetable does not state."
)


def extract_timetable(data: bytes, mime_type: str, filename: str) -> list[dict]:
    """A STARS timetable (screenshot, PDF or pasted text) -> its classes.

    The file itself goes to the model: the grid view is all layout, and even
    the table relies on rows inheriting the course code above them.
    Checking and normalising the fields is routes/timetable.py's job.
    """
    if mime_type not in DOCUMENT_MIME_TYPES and mime_type not in TEXT_MIME_TYPES:
        raise GeminiError(
            f"{mime_type or 'that file type'} is not supported. Upload a screenshot, a PDF or the copied text.", 415
        )
    client = _client()
    try:
        if mime_type in TEXT_MIME_TYPES:
            document = "TIMETABLE:\n" + data.decode("utf-8", errors="replace")[:TIMETABLE_MAX_CHARS]
        else:
            document = _document_part(client, data, mime_type, filename)
        response = client.models.generate_content(
            model=model_name(),
            contents=[document, TIMETABLE_PROMPT],
            config=types.GenerateContentConfig(
                temperature=0,
                response_mime_type="application/json",
                response_schema=Timetable,
            ),
        )
        timetable = Timetable.model_validate_json(response.text or "")
    except GeminiError:
        raise
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    return [c.model_dump() for c in timetable.classes]


# -- short-answer marking ---------------------------------------------------


class AnswerMark(BaseModel):
    score: float = Field(description="0.0 to 1.0: how much of the model answer's substance the student's answer has")
    covered: list[str] = Field(description="Key ideas the student got, 0-6 short phrases")
    missing: list[str] = Field(description="Key ideas from the model answer the student left out or got wrong, 0-6 short phrases")
    feedback: str = Field(description="Two or three sentences to the student: what was right, what to add, in plain words, with any maths in LaTeX $...$")


MARK_PROMPT = (
    "You are marking a university student's short written answer against a model answer. "
    "Judge the substance, not the wording: a correct idea in different words counts; a key word "
    "used without the idea does not. Be fair and specific. Score 1.0 only for an answer that "
    "covers every key idea correctly; 0.0 for an answer that is blank, off-topic or wrong throughout."
)


def mark_answer(question: str, model_answer: str, keywords: list[str], answer: str) -> dict:
    """The student's answer -> {score, covered, missing, feedback}."""
    client = _client()
    prompt = (
        f"QUESTION: {question}\n\n"
        f"MODEL ANSWER: {model_answer}\n\n"
        f"KEY IDEAS: {', '.join(keywords) if keywords else '(none listed)'}\n\n"
        f"STUDENT'S ANSWER: {answer}"
    )
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=[MARK_PROMPT, prompt],
            config=types.GenerateContentConfig(
                temperature=0,
                max_output_tokens=1024,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=AnswerMark,
            ),
        )
        mark = AnswerMark.model_validate_json(response.text or "")
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    mark.score = max(0.0, min(1.0, float(mark.score)))
    mark.covered, mark.missing = mark.covered[:6], mark.missing[:6]
    return mark.model_dump()


# -- chat -----------------------------------------------------------------

PROTEGE_SYSTEM_PROMPT = (
    "You are Protege, a friendly NTU study tutor. Ground every answer in the STUDENT MATERIALS "
    "below when relevant; quote or paraphrase them. If the answer is not in the materials, say so "
    "honestly and offer to quiz the student on what IS covered. Keep replies under 120 words, plain "
    "language, and end with one short follow-up question or suggestion."
)

Role = Literal["user", "assistant"]


def chat(messages: list[dict], context: str = "") -> str:
    """messages: [{"role": "user"|"assistant", "content": str}, ...] -> reply text."""
    client = _client()
    contents = [
        types.Content(
            role="model" if m["role"] == "assistant" else "user",
            parts=[types.Part.from_text(text=str(m["content"]))],
        )
        for m in messages
    ]
    system = PROTEGE_SYSTEM_PROMPT + ("\n\nSTUDENT MATERIALS:\n" + context if context else "")
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.4,
                max_output_tokens=700,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    reply = (response.text or "").strip()
    if not reply:
        raise GeminiError("The AI returned an empty reply.", 502)
    return reply


# -- Protege Mode: teach-back with two agents ------------------------------
#
# The charter's protege effect: the STUDENT teaches, the AI learns. Two agents
# take one turn each, in order, because the second depends on the first:
#
#   1. invigilator  marks the explanation against the source material and says
#                   what is wrong or missing. Structured output, never shown
#                   verbatim to the student.
#   2. student      a curious classmate who has not studied the topic. It asks
#                   about the gaps the invigilator just found, so its follow-up
#                   questions probe real weaknesses rather than wander.
#
# This is deliberately not the tutor in `chat()`: there the AI explains and the
# student reads; here the student explains and the AI questions.


class InvigilatorVerdict(BaseModel):
    """What the invigilator makes of the explanation so far."""

    understanding: float = Field(
        description="How well the student understands the topic, 0.0 to 1.0, judged only on what they have said"
    )
    accurate: bool = Field(description="True if nothing the student said contradicts the materials")
    inaccuracies: list[str] = Field(
        description="Statements that contradict the materials, quoted briefly. Empty if none."
    )
    gaps: list[str] = Field(
        description="Key points from the materials the student has not covered yet, 0-3 items, shortest first"
    )
    complete: bool = Field(
        description="True only when the explanation covers the topic well enough to stop"
    )
    feedback: str = Field(description="One or two sentences of feedback for the student, addressed to them")


INVIGILATOR_PROMPT = (
    "You are the invigilator in a teach-back session. A university student is explaining a topic "
    "in their own words to check they really understand it. You are marking them, not teaching them.\n"
    "Judge ONLY what the student has actually said in the transcript, against the COURSE MATERIALS. "
    "Be fair but do not give credit for things they did not say. A confident tone is not understanding.\n"
    "Set complete=true only once they have covered the topic's main points; a first short answer is "
    "almost never complete. If the materials do not cover something, do not count it as a gap."
)

STUDENT_PROMPT = (
    "You are a curious university student who has NOT studied this topic yet. Another student is "
    "teaching it to you. Stay in character as the learner throughout.\n\n"
    "Every reply does ONE of two things:\n"
    "(a) Normally: react briefly to what they just said, then ask exactly one question about "
    "something they said or left out. Prefer the WHAT THEY HAVE NOT COVERED list when it is given "
    "and ask about its first item, in your own words, as a genuine question rather than a quiz.\n"
    "(b) Only when that list is empty and you genuinely have nothing left to ask: do NOT ask a "
    "question. Instead thank them and say back, in one or two full sentences, the specific thing "
    "you now understand, naming the actual concepts they taught you. Never reply with only a short "
    "acknowledgement such as 'that makes sense' or 'got it' - that tells them nothing.\n\n"
    "Always:\n"
    "- Never explain the topic yourself and never state the answer first. You do not know it; that "
    "is the point.\n"
    "- If they said something that sounds off, say what confused you and ask them to go over it "
    "again. Do not correct them outright.\n"
    "- Be warm and natural. Between 15 and 70 words, always finishing your sentence. No preamble, "
    "no bullet points, no markdown."
)

# A teach-back transcript is short; this is plenty and keeps both calls fast.
PROTEGE_MAX_TURNS = 40


# Join and leave lines are shown to the classmates (so a newcomer can say
# "I just joined") but are not teaching: marking and recaps skip them.
EVENT_LABELS = {"join": "just joined the chat", "leave": "left the chat"}


def _teaching(messages: list[dict]) -> list[dict]:
    """The messages without join and leave lines."""
    return [m for m in messages if not m.get("event")]


def _transcript(messages: list[dict]) -> str:
    """The session so far, labelled by who spoke. Classmates go by the name
    they had when they said it, so the invigilator and the classmates both
    read a group conversation."""
    lines = []
    for m in messages[-PROTEGE_MAX_TURNS:]:
        if m["role"] == "user":
            who = "STUDENT (teaching)"
        elif m.get("event") in EVENT_LABELS:
            who = f"AI STUDENT {m.get('name') or ''} ({EVENT_LABELS[m['event']]})".replace("  ", " ")
        else:
            who = f"AI STUDENT {m['name']} (learning)" if m.get("name") else "AI STUDENT (learning)"
        lines.append(f"{who}: {str(m['content']).strip()}")
    return "\n".join(lines)


def protege_invigilate(messages: list[dict], topic: str, context: str = "") -> dict:
    """Mark the teach-back so far. Returns an InvigilatorVerdict as a dict."""
    client = _client()
    prompt = (
        f"TOPIC BEING TAUGHT: {topic}\n\n"
        f"COURSE MATERIALS:\n{context or '(none provided)'}\n\n"
        f"TRANSCRIPT:\n{_transcript(_teaching(messages))}"
    )
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=[INVIGILATOR_PROMPT, prompt],
            config=types.GenerateContentConfig(
                temperature=0.1,
                max_output_tokens=1024,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=InvigilatorVerdict,
            ),
        )
        verdict = InvigilatorVerdict.model_validate_json(response.text or "")
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    # The schema cannot express a range, and this score becomes a mastery row.
    verdict.understanding = max(0.0, min(1.0, float(verdict.understanding)))
    verdict.gaps = verdict.gaps[:3]
    verdict.inaccuracies = verdict.inaccuracies[:3]
    return verdict.model_dump()


def _protege_contents(messages: list[dict]) -> list:
    """A teach-back transcript as model/user turns. In the Protege chat the AI
    student speaks first, and a conversation sent to Gemini starts on the
    user's side, so a stand-in first turn goes in front."""
    recent = messages[-PROTEGE_MAX_TURNS:]
    contents = [
        types.Content(
            role="model" if m["role"] == "assistant" else "user",
            parts=[types.Part.from_text(text=str(m["content"]))],
        )
        for m in recent
    ]
    if contents and contents[0].role == "model":
        contents.insert(0, types.Content(role="user", parts=[types.Part.from_text(text="Ask me about it.")]))
    return contents


def protege_student_turn(messages: list[dict], topic: str, context: str = "", gaps: list[str] | None = None) -> str:
    """The AI student's next question, aimed at the gaps the invigilator found."""
    client = _client()
    contents = _protege_contents(messages)
    system = STUDENT_PROMPT + f"\n\nTOPIC THEY ARE TEACHING YOU: {topic}"
    if gaps:
        system += "\n\nWHAT THEY HAVE NOT COVERED (ask about the first one):\n" + "\n".join(
            f"- {g}" for g in gaps
        )
    if context:
        # Background only: it stops the AI student inventing facts, but it must
        # not start lecturing from it.
        system += (
            "\n\nCOURSE MATERIALS (for your understanding only - never quote or "
            "explain these back to them):\n" + context
        )
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=contents,
            # Thinking is off: with it on, the model spent most of the output
            # budget thinking and the visible reply was cut off mid-sentence.
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.7,
                max_output_tokens=512,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    reply = (response.text or "").strip()
    if not reply:
        raise GeminiError("Mentora had nothing to ask.", 502)
    return reply


# -- Mentora AI: a group of classmates --------------------------------------
#
# The student teaches 1 to 3 classmates at once, each with its own name and
# personality (routes/protege.py settings). The invigilator still marks once;
# then one call writes every classmate's reply, so cost and latency stay close
# to a single classmate and they do not repeat each other.


def _describe(c: dict, lead: bool = False, words: tuple[int, int] | None = None) -> str:
    """One classmate's line in the system prompt."""
    p = PERSONALITIES[c["personality"]]
    low, high = words or LENGTHS[c["length"]]["words"]
    push = CHALLENGES[c["challenge"]]["prompt"]
    tag = " (LEAD)" if lead else ""
    return f"- {c['id']} {c['name']}{tag}: {p['prompt']} {push} Messages {low}-{high} words.".replace("  ", " ")


class GroupMessage(BaseModel):
    agent: str = Field(description="The classmate's id, e.g. a2")
    content: str = Field(description="What they say, without their name in front")


class GroupTurn(BaseModel):
    messages: list[GroupMessage]


GROUP_PROMPT = (
    "You are writing the next replies of a small study group. The classmates below have NOT studied this "
    "topic; another student is teaching it to them. Each classmate has their own personality, length and "
    "manner: keep every one in character.\n\n"
    "Rules:\n"
    "- The LEAD speaks first and asks exactly ONE genuine question, about the first item of WHAT THEY HAVE "
    "NOT COVERED when it is given, in their own voice.\n"
    "- Each other classmate may add ONE short message: a reaction, agreement, confusion, or building on the "
    "lead's question. At most ONE of them may ask a second question; the rest ask none. Leave out a "
    "classmate with nothing useful to add. Never repeat what another said.\n"
    "- When WHAT THEY HAVE NOT COVERED is empty and nothing is left to ask, the lead thanks them and says back "
    "the specific thing they now understand; others may add one line of thanks.\n"
    "- Never explain the topic yourselves and never state the answer; you do not know it.\n"
    "- If the student said something that sounds off, a classmate says what confused them and asks them to "
    "go over it again, without correcting them outright.\n"
    "- Warm and natural, always finishing the sentence. No preamble, bullet points or markdown."
)


def _tidy_group(messages: list, classmates: list[dict], lead_id: str) -> list[dict]:
    """The model's messages -> [{agent, name, content}], lead first. Unknown
    ids are dropped, each classmate speaks at most once, and a name the
    model put in front ("Sam: ...") is taken off."""
    by_id = {c["id"]: c for c in classmates}
    seen: set[str] = set()
    out: list[dict] = []
    for m in messages:
        m = m.model_dump() if isinstance(m, BaseModel) else m
        agent = str(m.get("agent") or "").strip()
        content = str(m.get("content") or "")
        c = by_id.get(agent)
        if c is None or agent in seen:
            continue
        content = _strip_speaker(content, c).strip()
        if not content:
            continue
        seen.add(agent)
        out.append({"agent": agent, "name": c["name"], "content": content})
    if lead_id not in seen:
        raise GeminiError("Your classmates had nothing to ask. Please try again.", 502)
    out.sort(key=lambda m: m["agent"] != lead_id)  # stable: the others keep their order
    return out[: len(classmates)]


def _strip_speaker(content: str, c: dict) -> str:
    """'Sam: But why?', 'a2 Sam (LEAD): ...' or 'AI STUDENT Sam (learning): ...'
    -> just what they say. The model sometimes copies the transcript's labels."""
    names = "|".join(re.escape(x) for x in (c["name"], c["id"]))
    return re.sub(
        rf"^\s*\**\s*(?:AI STUDENT\s+)?(?:(?:{names})\s*)+(?:\((?:lead|learning)\)\s*)?\**\s*[:–—]\s*\**\s*", "", content, flags=re.I
    )


def _group_call(system: str, contents, creativity: float, budget: int) -> list:
    client = _client()
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=contents,
            # Thinking off, as for the single classmate: it ate the output budget.
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=float(creativity),
                max_output_tokens=budget,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=GroupTurn,
            ),
        )
        return GroupTurn.model_validate_json(response.text or "").messages
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err


def protege_group_turn(
    messages: list[dict],
    topic: str,
    classmates: list[dict],
    lead_id: str,
    creativity: float,
    context: str = "",
    gaps: list[str] | None = None,
) -> list[dict]:
    """The classmates' replies, lead first: [{agent, name, content}].

    Used for every chat, a group of one included, so a student who changes
    Mentora's personality hears it too."""
    people = "\n".join(_describe(c, c["id"] == lead_id) for c in classmates)
    system = GROUP_PROMPT + f"\n\nCLASSMATES:\n{people}\n\nTOPIC THEY ARE TEACHING YOU: {topic}"
    if gaps:
        system += "\n\nWHAT THEY HAVE NOT COVERED:\n" + "\n".join(f"- {g}" for g in gaps)
    if context:
        # Background only: it stops the classmates inventing facts, but they
        # must not start lecturing from it.
        system += (
            "\n\nCOURSE MATERIALS (for your understanding only - never quote or explain these back "
            "to them):\n" + context
        )
    contents = f"CONVERSATION SO FAR:\n{_transcript(messages)}\n\nWrite the classmates' next messages now."
    budget = 64 + sum(LENGTHS[c["length"]]["tokens"] for c in classmates)
    return _tidy_group(_group_call(system, contents, creativity, budget), classmates, lead_id)


MEMBERS_PROMPT = (
    "Classmates are joining or leaving a study group chat in which another student is teaching them. "
    "Write ONE line for each classmate listed, in character:\n"
    "- JOINING: says hi with their own name and, in their own voice, the kind of questions they will ask.\n"
    "- LEAVING: says a warm goodbye and thanks the student for teaching them.\n"
    "At most 25 words each. No questions, and never explain the topic. Warm and natural, finishing the "
    "sentence. No preamble, bullet points or markdown."
)
MEMBER_LINE_MAX_WORDS = 30
# Asked for in the prompt; a little under the hard cap above.
MEMBER_WORDS = (8, 25)


def protege_member_lines(
    joining: list[dict], leaving: list[dict], topic: str = "", creativity: float = 0.7
) -> dict[str, str]:
    """What classmates say on joining or leaving a live chat: {id: line}.
    One small call for all of them. A line that is missing, asks a question
    or runs long is left out, so the caller uses its fallback for it."""
    group = [*joining, *leaving]
    if not group:
        return {}
    system = MEMBERS_PROMPT
    if joining:
        system += "\n\nJOINING:\n" + "\n".join(_describe(c, words=MEMBER_WORDS) for c in joining)
    if leaving:
        system += "\n\nLEAVING:\n" + "\n".join(_describe(c, words=MEMBER_WORDS) for c in leaving)
    if topic:
        system += f"\n\nTOPIC BEING TAUGHT: {topic}"
    by_id = {c["id"]: c for c in group}
    lines: dict[str, str] = {}
    for m in _group_call(system, "Write the lines now.", creativity, 64 + 80 * len(group)):
        c = by_id.get(m.agent.strip())
        text = _strip_speaker(m.content, c).strip() if c else ""
        if c and text and "?" not in text and len(text.split()) <= MEMBER_LINE_MAX_WORDS:
            lines.setdefault(c["id"], text)
    return lines


RESURFACE_PROMPT = (
    "You are a curious university student. Another student has just taught you this week's topic, "
    "and taught it well. Now, like a real classmate, you remember something from an EARLIER WEEK "
    "that you never properly understood, and you ask them about it.\n\n"
    "Your reply:\n"
    "- Starts with a short, genuine thanks or reaction to what they just explained.\n"
    "- Then asks exactly ONE question about the EARLIER TOPIC. If anything they just said connects "
    "to it, start from that connection in your own words (\"wait, is that the same as the ... thing "
    "from week N?\"). If nothing connects, just say there's something from week N you never got.\n"
    "- Names the week, so they know which part of the course you mean.\n\n"
    "Never explain the earlier topic yourself and never hint at the answer; you do not know it. "
    "Be warm and natural, 20 to 70 words, always finishing your sentence. No preamble, no bullet "
    "points, no markdown."
)


def protege_resurface_question(
    messages: list[dict],
    current_topic: str,
    earlier_topic: str,
    earlier_week: int | None,
    context: str = "",
) -> str:
    """The AI student bringing back a weak topic from an earlier week.

    Asked once the current topic has been taught well (routes/protege.py
    decides when), so the teach-back doubles as spaced repetition: the student
    does not have to notice they are forgetting week 3, their classmate asks."""
    client = _client()
    contents = _protege_contents(messages)
    week = f"week {earlier_week}" if earlier_week else "an earlier week"
    system = (
        RESURFACE_PROMPT
        + f"\n\nTHIS WEEK'S TOPIC (they just taught it): {current_topic}"
        + f"\n\nEARLIER TOPIC TO ASK ABOUT ({week}): {earlier_topic}"
    )
    if context:
        system += (
            "\n\nCOURSE MATERIALS ON THE EARLIER TOPIC (for your understanding only - never quote "
            "or explain these back to them):\n" + context
        )
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.7,
                max_output_tokens=512,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    reply = (response.text or "").strip()
    if not reply:
        raise GeminiError("Mentora had nothing to ask.", 502)
    return reply


class RecapTopic(BaseModel):
    topic: str = Field(description="The topic, as named in the chat")
    points: list[str] = Field(
        description="3-6 key learning points on this topic from what the student taught, each one short, correct sentence"
    )


class ChatRecap(BaseModel):
    intro: str = Field(description="One warm line in the classmate's voice, e.g. 'Here's what I learned from you today!'")
    topics: list[RecapTopic]
    revisit: list[str] = Field(
        description="0-3 things the student should go over again, each naming its week when known. Empty if none."
    )


RECAP_PROMPT = (
    "You are a university classmate who has just been taught several topics by another student in a chat. "
    "The chat is over. Write the key learning points of the chat so they can revise from it later.\n"
    "- For every topic below, 3-6 short points: the key ideas, definitions, formulas and reasoning a student "
    "should take away, in clear correct sentences. Keep formulas in LaTeX ($...$).\n"
    "- Build them from what they taught you. Where they got something wrong, left a key idea out, or barely "
    "explained the topic at all, take the correct points from the COURSE MATERIALS instead, so the recap is "
    "something they can revise from and every point can be trusted.\n"
    "- revisit: the few things the MARKING says they missed or got wrong, naming the week.\n"
    "No greetings beyond the intro line, no markdown headings."
)


def protege_chat_summary(topics: list[dict], context: str = "", classmates: list[dict] | None = None) -> dict:
    """The classmates' recap when a Mentora AI chat ends: the key learning
    points of each topic the student explained, plus what to go over again.
    `topics` are {topic, week, understanding, gaps, inaccuracies, feedback,
    transcript}. With more than one classmate the intro speaks for the group,
    in the first classmate's voice. The recap is for revising, so personality
    sets only that one line. Returns a ChatRecap as a dict."""
    client = _client()
    instructions = RECAP_PROMPT
    if classmates and len(classmates) > 1:
        first = classmates[0]
        instructions += (
            "\nThe student taught a group of classmates, so the intro speaks for all of them "
            "(e.g. 'Here's what we learned from you today!'), in the voice of "
            f"{first['name']}: {PERSONALITIES[first['personality']]['prompt']}"
        )
    blocks = []
    for t in topics:
        week = f"Week {t['week']} · " if t.get("week") else ""
        marking = (
            f"MARKING: understood {round(float(t['understanding']) * 100)}%"
            if t.get("understanding") is not None
            else "MARKING: not answered"
        )
        if t.get("gaps"):
            marking += "; missed: " + "; ".join(t["gaps"])
        if t.get("inaccuracies"):
            marking += "; got wrong: " + "; ".join(t["inaccuracies"])
        blocks.append(f"TOPIC: {week}{t['topic']}\n{marking}\nCHAT:\n{_transcript(_teaching(t.get('transcript') or []))}")
    prompt = "\n\n---\n\n".join(blocks)
    if context:
        prompt += "\n\nCOURSE MATERIALS (for correcting points only):\n" + context
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents=[instructions, prompt],
            config=types.GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=4096,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                response_mime_type="application/json",
                response_schema=ChatRecap,
            ),
        )
        recap = ChatRecap.model_validate_json(response.text or "")
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    out = recap.model_dump()
    out["topics"] = [{**t, "points": t["points"][:6]} for t in out["topics"]]
    out["revisit"] = out["revisit"][:3]
    return out

OPEN_QUESTION_PROMPT = (
    "You are a {who} who has NOT studied this topic yet, and you are asking "
    "the student to teach you. You open a new part of an ongoing chat.\n"
    "Write ONE short message that:\n"
    "- if a PREVIOUS TOPIC is given, starts with half a sentence closing it warmly (e.g. thanking them "
    "for explaining it) - never a summary of it. If none is given, nothing has been said yet: open with "
    "a short friendly hello, never thanks or 'that made sense';\n"
    "- then asks exactly ONE genuine question about the NEW TOPIC that makes them explain a core idea "
    "of it in their own words. Mention its week naturally when given (\"something from week 3...\").\n"
    "Never explain the topic or hint at the answer: you do not know it. {low} to {high} words, warm and "
    "natural, finishing your sentence. No preamble, no bullet points, no markdown."
)

GROUP_OPEN_PROMPT = (
    "You are opening a new chat for a small study group. The classmates below have NOT studied this topic; "
    "another student is about to teach it to them. Keep every classmate in character.\n"
    "Write:\n"
    "- First, the LEAD's message: a short friendly hello, then exactly ONE genuine question about the NEW "
    "TOPIC that makes them explain a core idea of it in their own words. Mention its week naturally when "
    "given. In the lead's own voice and length.\n"
    "- Then ONE short hello from each other classmate, in character: their name and, in a few words, the "
    "kind of question they will ask (e.g. \"Hi, I'm Sam. I'll be the one asking 'but why?'\"). 8 to 25 "
    "words each, and no question about the topic.\n"
    "Never explain the topic or hint at the answer: you do not know it. Warm and natural, finishing every "
    "sentence. No preamble, bullet points or markdown."
)

# An opening question is shorter than a reply: Normal keeps today's 15-50.
OPEN_WORDS = {1: (10, 30), 2: (15, 50), 3: (30, 90)}
HELLO_TOKENS = 120


def protege_open_question(
    topic: str,
    week: int | None = None,
    context: str = "",
    previous_topic: str | None = None,
    lead: dict | None = None,
    others: list[dict] | None = None,
    creativity: float = 0.7,
) -> str | list[dict]:
    """The lead classmate's first question on a topic the app chose for it.

    In the Mentora AI chat the student does not pick what to teach: the app
    picks (routes/protege.next_topic) and a classmate opens with a question,
    so the conversation always starts on their side.

    With `others` (a new group chat only) it returns [{agent, name, content}]:
    the lead's question first, then one hello from each of the others.
    Otherwise it returns the question alone."""
    topic_line = f"\n\nNEW TOPIC: {topic}" + (f" (week {week})" if week else "")
    materials = (
        "\n\nCOURSE MATERIALS ON THE NEW TOPIC (for your understanding only - never quote or "
        "explain these to them):\n" + context
        if context
        else ""
    )
    previous = f"\n\nPREVIOUS TOPIC (they just explained it): {previous_topic}" if previous_topic else ""
    words = OPEN_WORDS[lead["length"]] if lead else OPEN_WORDS[2]

    if lead and others:
        people = "\n".join([_describe(lead, True, words), *(_describe(c) for c in others)])
        system = GROUP_OPEN_PROMPT + f"\n\nCLASSMATES:\n{people}" + topic_line + previous + materials
        budget = 64 + LENGTHS[lead["length"]]["tokens"] + HELLO_TOKENS * len(others)
        group = [lead, *others]
        return _tidy_group(_group_call(system, "Write the messages now.", creativity, budget), group, lead["id"])

    if lead:
        system = OPEN_QUESTION_PROMPT.format(who="university classmate", low=words[0], high=words[1])
        system += "\n\nYOU ARE:\n" + _describe(lead, False, words)
    else:
        system = OPEN_QUESTION_PROMPT.format(who="curious university classmate", low=words[0], high=words[1])
    system += topic_line + previous + materials
    client = _client()
    try:
        response = client.models.generate_content(
            model=model_name(),
            contents="Write your message now.",
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=float(creativity),
                max_output_tokens=512,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    reply = _strip_speaker((response.text or "").strip(), lead).strip() if lead else (response.text or "").strip()
    if not reply:
        raise GeminiError("Your classmate had nothing to ask. Please try again.", 502)
    return reply


def shuffle_options(options: list[str], answer: int, rng) -> tuple[list[str], int]:
    """Options in a new order from rng.shuffle, and where the correct one went."""
    order = list(range(len(options)))
    rng.shuffle(order)
    return [options[i] for i in order], order.index(answer) if 0 <= answer < len(options) else answer


# -- embeddings -----------------------------------------------------------

# Batches embedded at once. Each batch is one HTTP call spent waiting on the
# API, so a few in parallel cut a long document's embedding time several-fold.
EMBED_PARALLEL = 4
# Waits before trying a batch again when the API says it is over quota.
EMBED_RETRY_WAITS = (5.0, 15.0, 30.0)


def embed_texts(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """Texts -> 768-dimensional vectors, in input order. Documents are embedded
    with RETRIEVAL_DOCUMENT and questions with RETRIEVAL_QUERY; the chunk
    pipeline normalises them to unit length before storing."""
    if not texts:
        return []
    client = _client()

    def embed_batch(batch: list[str]) -> list[list[float]]:
        # Indexing follows straight after a long read, when the quota is at
        # its lowest: a refusal is waited out rather than losing the index.
        for wait in (*EMBED_RETRY_WAITS, None):
            try:
                response = client.models.embed_content(
                    model=embedding_model_name(),
                    contents=batch,
                    config=types.EmbedContentConfig(
                        task_type=task_type, output_dimensionality=EMBEDDING_DIMENSIONS
                    ),
                )
                break
            except Exception as err:  # noqa: BLE001
                if not _busy(err) or wait is None:
                    raise
                time.sleep(wait)
        got = [list(e.values) for e in (response.embeddings or [])]
        if len(got) != len(batch):
            raise GeminiError("The embedding model returned the wrong number of vectors.", 502)
        return got

    # A batch is full at EMBED_BATCH texts or EMBED_BATCH_CHARS characters,
    # whichever comes first: the call has a token limit as well as a count.
    batches: list[list[str]] = [[]]
    size = 0
    for text in texts:
        if batches[-1] and (len(batches[-1]) >= EMBED_BATCH or size + len(text) > EMBED_BATCH_CHARS):
            batches.append([])
            size = 0
        batches[-1].append(text)
        size += len(text)
    vectors: list[list[float]] = []
    try:
        # map() keeps input order, so vectors still line up with texts.
        with ThreadPoolExecutor(max_workers=min(EMBED_PARALLEL, len(batches))) as pool:
            for got in pool.map(embed_batch, batches):
                vectors.extend(got)
    except GeminiError:
        raise
    except Exception as err:  # noqa: BLE001
        raise _translate(err) from err
    return vectors
