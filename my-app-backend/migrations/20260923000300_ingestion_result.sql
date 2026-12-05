-- Asynchronous uploads: give an ingestion job somewhere to put its answer.
--
-- `ingestions` has tracked status since 20260916000001_pdf_ingestion.sql but
-- nothing ever wrote to it, because /api/upload did the whole extraction
-- inside the request. That worked locally and failed on Render, where a
-- request has to finish before the worker's timeout; the job now runs in the
-- background and the browser polls this row.
--
-- Two columns:
--   result       what the upload used to return, so a poll can hand the
--                browser exactly the payload the synchronous route did.
--   content_type which kind of document this is, needed to resume or report
--                a job without re-reading the file.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260923000300_ingestion_result.sql
-- Safe to re-run.

begin;

alter table ingestions
  add column if not exists result       jsonb,
  add column if not exists content_type content_type;

-- Polling reads one row by id and user; listing shows a student their recent
-- uploads. Both are covered by the existing ingestions_user_id_idx, so the
-- only new index needed is for finding jobs abandoned by a restarted worker.
create index if not exists ingestions_unfinished_idx
  on ingestions (updated_at)
  where status not in ('done', 'failed');

commit;
