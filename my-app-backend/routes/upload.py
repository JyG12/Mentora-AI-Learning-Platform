"""File upload route.

Takes a document from the browser and reads it into a classroom.

Reading runs to tens of seconds and sometimes minutes, which is longer than a
production request should be held open: gunicorn kills a worker that takes too
long, which is why this used to work locally and fail on Render. So the route
records an `ingestions` row, hands the work to a small pool
(ingestion_jobs.py) and returns `202`. The browser polls
`GET /api/ingestions/<id>`; once the status is `done`, `result` holds the
payload this route used to return inline.

  POST /api/upload            multipart: file, content_type, module_id|module_code -> 202 job
  GET  /api/ingestions/<id>   that job's progress, and its result when finished
  GET  /api/ingestions        the caller's recent uploads

Which extractor reads what: Word, PowerPoint and Excel in process, by docling
where its optional extras are installed and otherwise by office_extract, which
reads the file's own XML and ships by default. Everything else goes to Gemini
(gemini.py), or to the old ai service at AI_SERVICE_URL when no Gemini key is
set.

The frontend has one upload slot per kind of document, so every upload says
what it is (`content_type`, the module_contents enum) and which module it
belongs to: `module_id` when the classroom came from /api/dashboard, else
`module_code` (the classroom's code) and the module is created on first use.
The module is resolved before the job starts, so a module that is not the
caller's is a plain 403 now rather than a job that fails a minute later.

Then AI reads it into the course plan (course_plan.py): an outline becomes the
weekly plan and assessment schedule, and every other upload gets a summary and
a teaching week. Both are best effort; the document is stored either way.
"""

from __future__ import annotations

import mimetypes
import os

import requests
from flask import Blueprint, current_app, g, jsonify, request

import course_plan
import docling_extract
import gemini
import ingestion_jobs
import office_extract
import ingest
import routes.schedule as schedule_routes
from auth import require_auth
from models import ContentType

bp = Blueprint("upload", __name__)


class ExtractionError(RuntimeError):
    """An extractor refused the document. `status` is the HTTP status to relay."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status

CONTENT_TYPES = {ct.value for ct in ContentType}

# Matches the course-files bucket limit in the migration and the ai service's
# own cap, so an oversized file is rejected here instead of being streamed on.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

# docling is slow on a scanned course PDF and the first request also pays for
# loading its models, so allow well past the usual 10-60s.
EXTRACT_TIMEOUT_SECONDS = 600

# Browsers leave the mime type blank or generic for some extensions.
_EXTENSION_TYPES = {
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".html": "text/html",
    ".htm": "text/html",
    ".webp": "image/webp",
    # mimetypes only knows these if the machine's registry/mime.types lists
    # them, and the browser leaves the type blank often enough to matter.
    # Getting them wrong sends an office file to Gemini, which cannot read it.
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _mime_type(filename: str, declared: str | None) -> str:
    if declared and declared != "application/octet-stream":
        return declared
    ext = os.path.splitext(filename)[1].lower()
    return _EXTENSION_TYPES.get(ext) or mimetypes.guess_type(filename)[0] or "application/octet-stream"


def _forward_to_ai_service(filename: str, data: bytes, mime_type: str):
    """Legacy path: the docling ai service's /extract."""
    ai_service_url = os.environ.get("AI_SERVICE_URL", "http://localhost:8001")
    try:
        resp = requests.post(
            f"{ai_service_url}/extract",
            files={"file": (filename, data, mime_type)},
            timeout=EXTRACT_TIMEOUT_SECONDS,
        )
    except requests.ConnectionError:
        return None, ({"error": "AI service is unreachable. Is it running?"}, 502)
    except requests.Timeout:
        return None, ({"error": "Extraction timed out"}, 504)
    try:
        payload = resp.json()
    except ValueError:
        current_app.logger.error("AI service returned non-JSON (%s): %.200s", resp.status_code, resp.text)
        return None, ({"error": "AI service returned an unexpected response"}, 502)
    if not resp.ok or not isinstance(payload, dict):
        return None, (payload if isinstance(payload, dict) else {"error": "Extraction failed"}, resp.status_code)
    return payload, None


def _extract(data: bytes, mime_type: str, filename: str, on_progress=None) -> dict:
    """Read the document with whichever extractor handles its type.

    `on_progress(pages_read, pages, waiting)` is called while a long PDF is read.
    Raises ExtractionError, carrying the status the route should relay.
    """
    if docling_extract.handles(mime_type):
        # Office formats Gemini cannot read natively. Two readers can: docling,
        # which is richer but optional (requirements-docling.txt pulls PyTorch,
        # too big for Render's free plan), and office_extract, which reads the
        # file's own XML and ships by default. Prefer docling where it exists,
        # otherwise the light reader, so office uploads work everywhere.
        if docling_extract.is_available():
            reader, name, failure = docling_extract, "docling", docling_extract.DoclingError
        else:
            reader, name, failure = office_extract, "office", office_extract.OfficeError
        try:
            payload = reader.extract_document(data, mime_type, filename)
        except failure as err:
            raise ExtractionError(str(err), err.status) from err
        except (docling_extract.DoclingUnavailable, office_extract.OfficeUnavailable) as err:
            raise ExtractionError(
                "Word, PowerPoint and Excel files are not supported on this server yet. "
                "Please upload a PDF.",
                503,
            ) from err
        except Exception as err:
            current_app.logger.exception("%s extraction failed for %s", name, filename)
            raise ExtractionError("The document could not be read. Please try again.", 502) from err
        payload["extractor"] = name
        return payload

    if gemini.is_configured():
        try:
            payload = gemini.extract_document(data, mime_type, filename, on_progress)
        except gemini.GeminiError as err:
            raise ExtractionError(str(err), err.status) from err
        except Exception as err:
            current_app.logger.exception("Gemini extraction failed for %s", filename)
            raise ExtractionError("The AI could not read this document. Please try again.", 502) from err
        payload["extractor"] = "gemini"
        return payload

    payload, failure = _forward_to_ai_service(filename, data, mime_type)
    if failure:
        body, status = failure
        raise ExtractionError(body.get("error", "Extraction failed"), status)
    payload["extractor"] = "ai-service"
    return payload


NEEDS_PLAN = (
    "Add the weekly topics first: upload the course outline, or type them in under Course info. "
    "Your notes are then split by week and the questions follow each week's topic."
)


def _has_weekly_topics(module_id: str) -> bool:
    try:
        return any(w.get("lecture_topic") or w.get("tutorial_topic") for w in course_plan._plan_topics(module_id))
    except Exception:  # noqa: BLE001 - a lookup failure must not block the upload
        current_app.logger.exception("Could not read the weekly topics of %s", module_id)
        return True


def _run_job(user_id: str, module: dict, content_type: str, filename: str, mime_type: str, data: bytes):
    """The whole upload, as a background job. Returns the payload to store.

    Identical work to the old inline route, in the same order; only the status
    updates around it are new.
    """

    def run(ingestion_id: str) -> dict:
        ingestion_jobs.update(ingestion_id, status="extracting")

        def reading(pages_read: int, pages: int, waiting: bool = False) -> None:
            note = " (the AI is busy, so this is going slower)" if waiting else ""
            ingestion_jobs.set_progress(ingestion_id, f"Reading pages: {pages_read} of {pages}{note}")

        payload = _extract(data, mime_type, filename, reading)
        ingestion_jobs.clear_progress(ingestion_id)
        payload.update({"content_type": content_type, "module_id": module["module_id"], "user_id": user_id})

        ingestion_jobs.update(ingestion_id, status="saving")
        try:
            stored = ingest.ingest_document(
                user_id=user_id,
                module=module,
                content_type=content_type,
                filename=filename,
                mime_type=mime_type,
                data=data,
                markdown=payload.get("markdown", ""),
                extractor=payload["extractor"],
                page_count=payload.get("pages") if isinstance(payload.get("pages"), int) else None,
            )
        except Exception:
            current_app.logger.exception("Could not store document %s", filename)
            payload["stored"] = False
            payload["storage_error"] = "The document was read but could not be saved."
            return payload
        payload.update(stored)
        payload["stored"] = True
        payload.update(_read_into_plan(stored, content_type, filename, payload.get("markdown", "")))
        if payload.get("plan_built") or (payload.get("analysis") or {}).get("assessments_added"):
            # Dated assessments the document announced go straight onto the calendar.
            payload["calendar"] = schedule_routes.sync_milestones(user_id, [module["module_id"]])
        return payload

    return run


@bp.post("/api/upload")
@require_auth
def upload():
    """multipart/form-data with `file` and `content_type` (and an optional
    `module_id` or `module_code`) -> 202 with an ingestion job.

    The reading itself happens in the background, because it takes tens of
    seconds to minutes and a request that long does not survive a production
    worker. Poll `GET /api/ingestions/<id>` for progress; when its status is
    `done`, `result` is the payload this route used to return inline.
    """
    upload_file = request.files.get("file")
    if upload_file is None or not upload_file.filename:
        return jsonify({"error": "Request must include a 'file' part"}), 400

    content_type = (request.form.get("content_type") or "").strip()
    if content_type not in CONTENT_TYPES:
        return jsonify({"error": "content_type must be one of: " + ", ".join(sorted(CONTENT_TYPES))}), 400
    module_id = (request.form.get("module_id") or "").strip() or None
    module_code = (request.form.get("module_code") or "").strip() or None

    filename = upload_file.filename
    data = upload_file.read()
    mime_type = _mime_type(filename, upload_file.mimetype)

    legacy = docling_extract.legacy_advice(mime_type)
    if legacy:
        # A pre-2007 Office file cannot be read by anything here, so answer on
        # the format rather than starting a job that is certain to fail.
        return jsonify({"error": legacy}), 415
    if not data:
        return jsonify({"error": "That file is empty."}), 400

    # Resolving the module is a couple of queries, so it happens here rather
    # than in the job: a module that is not the caller's should be a plain 403
    # now, not a job that fails a minute later.
    try:
        module = ingest.resolve_module(g.user_id, module_id, module_code)
    except ingest.NotOwner:
        return jsonify({"error": "That module is not yours."}), 403
    except Exception:
        current_app.logger.exception("Could not resolve a module for %s", g.user_id)
        return jsonify({"error": "Could not file this upload under a module. Please try again."}), 502

    # Everything but the outline is filed by week and has its questions written
    # week by week, which needs the weekly topics: from the outline, or typed
    # into Course info.
    if content_type != "course_outline" and not _has_weekly_topics(module["module_id"]):
        return jsonify({"error": NEEDS_PLAN}), 409

    try:
        job = ingestion_jobs.create(
            user_id=g.user_id,
            workspace_id=module["workspace_id"],
            module_id=module["module_id"],
            filename=filename,
            content_type=content_type,
        )
    except Exception:
        current_app.logger.exception("Could not record an upload for %s", g.user_id)
        return jsonify({"error": "Could not start this upload. Please try again."}), 502

    ingestion_jobs.submit(
        current_app._get_current_object(),
        job["ingestion_id"],
        _run_job(g.user_id, module, content_type, filename, mime_type, data),
    )
    return jsonify(ingestion_jobs.shape(job)), 202


@bp.get("/api/ingestions/<ingestion_id>")
@require_auth
def ingestion_status(ingestion_id: str):
    """Progress of one upload. `result` is filled once `status` is `done`."""
    # Jobs whose worker was restarted would otherwise poll forever.
    ingestion_jobs.maybe_sweep()
    try:
        job = ingestion_jobs.get(g.user_id, ingestion_id)
    except Exception:
        current_app.logger.exception("Could not read ingestion %s", ingestion_id)
        return jsonify({"error": "Could not check this upload. Please try again."}), 502
    if job is None:
        return jsonify({"error": "That upload is not yours."}), 404
    response = jsonify(ingestion_jobs.shape(job))
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/api/ingestions")
@require_auth
def ingestion_list():
    """The caller's recent uploads, newest first."""
    ingestion_jobs.maybe_sweep()
    try:
        jobs = ingestion_jobs.recent(g.user_id)
    except Exception:
        current_app.logger.exception("Could not list ingestions for %s", g.user_id)
        return jsonify({"error": "Could not list your uploads. Please try again."}), 502
    response = jsonify({"ingestions": [ingestion_jobs.shape(j) for j in jobs]})
    response.headers["Cache-Control"] = "no-store"
    return response


def _read_into_plan(stored: dict, content_type: str, filename: str, markdown: str) -> dict:
    """Best effort, like chunking: the upload is stored whatever happens here.

    A course outline becomes the weekly plan and assessment schedule
    (plan_built, plan | plan_error); a lecture, tutorial or past paper gets its
    week and summary (analysed, analysis | analysis_error).
    """
    is_outline = content_type == "course_outline"
    if not is_outline and content_type not in course_plan.ANALYSED_TYPES:
        return {}
    ok_key, error_key = ("plan_built", "plan_error") if is_outline else ("analysed", "analysis_error")
    what = "The course plan could not be built from this outline" if is_outline else "This upload could not be summarised"
    if not markdown.strip():
        return {ok_key: False, error_key: f"{what}: no text was read from it."}
    if not gemini.is_configured():
        return {ok_key: False, error_key: f"{what}: AI is not configured on the server (GEMINI_API_KEY)."}
    try:
        if is_outline:
            plan = course_plan.build_from_outline(stored["module_id"], stored["content_id"], markdown)
            return {ok_key: True, "plan": plan}
        analysis = course_plan.analyse_upload(
            stored["module_id"], stored["content_id"], content_type, filename, markdown,
            stored.get("week_number"), stored.get("week_to"),
        )
        return {ok_key: True, "analysis": analysis, "week_number": analysis["week_number"], "week_to": analysis.get("week_to")}
    except gemini.GeminiError as err:
        current_app.logger.warning("AI read of %s failed: %s", filename, err)
        return {ok_key: False, error_key: f"{what}: {err}"}
    except Exception:
        current_app.logger.exception("AI read of %s failed", filename)
        return {ok_key: False, error_key: f"{what}. You can try again later."}
