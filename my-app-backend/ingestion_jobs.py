"""Uploads that outlive the request that started them.

/api/upload used to do the whole job inline: extract with Gemini, store,
chunk, embed, then read the course plan off it. That runs to tens of seconds
and sometimes minutes, which is fine under the Flask development server and
fatal under gunicorn, where the worker is killed if a request takes too long.
Raising the timeout hid it; this removes it.

Now the route stores the file's bytes, creates an `ingestions` row, hands the
work to a small pool and returns `202` immediately. The browser polls
`GET /api/ingestions/<id>` and gets the same payload the synchronous route
returned once `status` reaches `done`.

    pending -> extracting -> saving -> done
                                    \\-> failed

The pool is deliberately small. A free Render instance has 512MB and one
worker, so two extractions at once is already generous; the rest queue.

**A job does not survive a restart.** Render redeploys and idle spin-downs
kill in-flight work, and there is no external queue here to recover it. Rather
than leave a row claiming to be extracting forever, `sweep_stale` marks
anything untouched for too long as failed, and the poll route calls it. The
student sees an upload that failed and can retry, which is the honest outcome.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from supabase_client import get_supabase_admin

log = logging.getLogger(__name__)

# Three at a time on a 512MB instance; further uploads wait their turn.
MAX_CONCURRENT_JOBS = 3
_pool = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_JOBS, thread_name_prefix="ingest")

# A job untouched for this long is not coming back: the worker that owned it
# was restarted. Comfortably longer than the slowest real extraction.
STALE_AFTER = timedelta(minutes=15)

# The columns the browser polls for. `result` carries the finished payload.
JOB_COLUMNS = (
    "ingestion_id, user_id, module_id, filename, content_type, status, error, "
    "content_id, result, created_at, updated_at"
)

TERMINAL = ("done", "failed")

# What the student is told while each stage runs. The browser shows these, so
# they describe the document rather than the machinery.
STATUS_MESSAGE = {
    "pending": "Waiting to start…",
    "uploading": "Receiving your file…",
    "extracting": "Reading your document…",
    "saving": "Filing it under your classroom…",
    "done": "Done.",
    "failed": "This upload failed.",
}


# How far a running job has got, in the student's words ("Reading pages: 12 of
# 60"). Kept in memory, like the job itself: it is only ever worth reading
# while the worker that is doing the work is alive.
_progress: dict[str, str] = {}
_touched: dict[str, datetime] = {}
# A long read reports progress without changing status; touching the row this
# often keeps sweep_stale from taking a healthy job for a dead one.
TOUCH_EVERY = timedelta(minutes=1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def set_progress(ingestion_id: str, message: str) -> None:
    """Say how far a running job has got; the next poll shows it."""
    _progress[ingestion_id] = message
    last = _touched.get(ingestion_id)
    if last is None:
        _touched[ingestion_id] = _now()
    elif _now() - last >= TOUCH_EVERY:
        _touched[ingestion_id] = _now()
        update(ingestion_id, updated_at=_now().isoformat())


def clear_progress(ingestion_id: str) -> None:
    _progress.pop(ingestion_id, None)
    _touched.pop(ingestion_id, None)


def create(user_id: str, workspace_id: str, module_id: str | None, filename: str, content_type: str) -> dict:
    """Record a new job as pending and return the row."""
    row = {
        "user_id": user_id,
        "workspace_id": workspace_id,
        "module_id": module_id,
        "filename": filename,
        "content_type": content_type,
        "status": "pending",
    }
    return get_supabase_admin().table("ingestions").insert(row).execute().data[0]


def update(ingestion_id: str, **fields) -> None:
    """Move a job along. Never raises: losing a status update must not lose the job."""
    try:
        get_supabase_admin().table("ingestions").update(fields).eq("ingestion_id", ingestion_id).execute()
    except Exception:  # noqa: BLE001
        log.exception("could not update ingestion %s", ingestion_id)


def get(user_id: str, ingestion_id: str) -> dict | None:
    """One job belonging to this user, or None."""
    rows = (
        get_supabase_admin()
        .table("ingestions")
        .select(JOB_COLUMNS)
        .eq("ingestion_id", ingestion_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
    )
    return rows[0] if rows else None


def recent(user_id: str, limit: int = 20) -> list[dict]:
    return (
        get_supabase_admin()
        .table("ingestions")
        .select(JOB_COLUMNS)
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
        .data
    )


def sweep_stale() -> int:
    """Fail jobs whose worker died. Returns how many were swept.

    Cheap enough to call on every poll: one indexed update over a handful of
    unfinished rows (ingestions_unfinished_idx).
    """
    cutoff = (_now() - STALE_AFTER).isoformat()
    try:
        rows = (
            get_supabase_admin()
            .table("ingestions")
            .update(
                {
                    "status": "failed",
                    "error": "The server restarted while this upload was being read. Please try again.",
                }
            )
            .lt("updated_at", cutoff)
            .not_.in_("status", list(TERMINAL))
            .execute()
            .data
        )
        if rows:
            log.warning("swept %d stale ingestion(s)", len(rows))
        return len(rows)
    except Exception:  # noqa: BLE001 - sweeping is housekeeping, never fatal
        log.exception("could not sweep stale ingestions")
        return 0


def shape(job: dict) -> dict:
    """A job as the browser sees it."""
    status = job["status"]
    return {
        "ingestion_id": job["ingestion_id"],
        "filename": job["filename"],
        "content_type": job.get("content_type"),
        "module_id": job.get("module_id"),
        "status": status,
        "message": (
            _progress.get(job["ingestion_id"]) if status not in TERMINAL else None
        )
        or STATUS_MESSAGE.get(status, status),
        "done": status in TERMINAL,
        "error": job.get("error"),
        # Present only once the work finished; this is what /api/upload used
        # to return directly.
        "result": job.get("result") if status == "done" else None,
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
    }


def submit(app, ingestion_id: str, run) -> None:
    """Run `run()` on the pool, inside an app context, recording the outcome.

    `run` returns the payload to store as the job's result. Anything it raises
    becomes the job's error: the browser is polling and has no other way to
    learn that the work stopped.
    """

    def task() -> None:
        with app.app_context():
            try:
                result = run(ingestion_id)
            except Exception as err:  # noqa: BLE001 - the poll is the only reporting channel
                clear_progress(ingestion_id)
                log.exception("ingestion %s failed", ingestion_id)
                update(
                    ingestion_id,
                    status="failed",
                    error=str(err) or "This upload could not be read. Please try again.",
                )
                return
            clear_progress(ingestion_id)
            update(
                ingestion_id,
                status="done",
                error=None,
                result=result,
                content_id=result.get("content_id"),
            )

    _pool.submit(task)


def queue_depth() -> int:
    """Jobs waiting for a slot, for the health endpoint."""
    return _pool._work_queue.qsize()  # noqa: SLF001 - no public accessor exists


_sweep_lock = threading.Lock()
_last_sweep = datetime.min.replace(tzinfo=timezone.utc)
SWEEP_EVERY = timedelta(minutes=1)


def maybe_sweep() -> None:
    """Sweep at most once a minute however often the browser polls."""
    global _last_sweep
    with _sweep_lock:
        if _now() - _last_sweep < SWEEP_EVERY:
            return
        _last_sweep = _now()
    sweep_stale()
