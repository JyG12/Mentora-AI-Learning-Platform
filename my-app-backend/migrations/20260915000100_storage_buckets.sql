-- Private Storage buckets for original documents and extraction payloads.
--
--   originals   : uploaded source files
--                 {workspace_id}/{module_id}/{document_id}/{filename}
--   extractions : extraction JSON too large to keep inline in
--                 document_extractions.payload
--                 {workspace_id}/{module_id}/{document_id}/{extraction_id}.json
--
-- No storage policies are added: the publishable key cannot read or write
-- either bucket. The Flask backend uses SUPABASE_SECRET_KEY and enforces
-- ownership itself. The old "test" bucket is not used.
--
-- Only touches storage.buckets, so it is independent of the documents /
-- document_extractions migration and can run before or after it.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260915000100_storage_buckets.sql

-- file_size_limit is bytes; 50 MB is the Free plan's per-file upload cap.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values
  ('originals',   'originals',   false, 52428800, null),
  ('extractions', 'extractions', false, 52428800, array['application/json'])
on conflict (id) do update
  set public             = excluded.public,
      file_size_limit    = excluded.file_size_limit,
      allowed_mime_types = excluded.allowed_mime_types;
