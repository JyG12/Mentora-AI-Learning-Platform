-- PDF ingestion: upload jobs + the learning-outcome checklist.
--
-- Context: users drop any course PDF (course outline, lecture slides, tutorial,
-- past paper) on the app. The backend stores the file, hands it to the ai
-- service (docling -> markdown -> Claude), and writes the result back into
-- module_contents + the matching detail table. Because that round trip takes
-- 10-60s, the upload is a background job tracked in `ingestions` and polled by
-- the frontend, rather than a blocking request.
--
-- Course outlines get one extra product: every learning outcome Claude finds
-- becomes a `learning_outcomes` row the student can confirm or dismiss, and
-- they can append their own.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260916000001_pdf_ingestion.sql

-- 1. Storage bucket for the raw uploads. Private: files are served through
--    short-lived signed URLs minted by the backend, never public links.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('course-files', 'course-files', false, 52428800, array['application/pdf'])
on conflict (id) do nothing;

-- Owners read their own objects. The backend uses the secret key (which
-- bypasses RLS) but the browser may also read via signed URLs, and a direct
-- authenticated read should still be scoped to the uploader. Objects are keyed
-- <user_id>/<module_id>/<uuid>.pdf, so the first path segment is the owner.
create policy "course-files: read own objects"
  on storage.objects for select to authenticated
  using (
    bucket_id = 'course-files'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

-- 2. Ingestion jobs.
create type ingestion_status as enum (
  'pending',     -- row created, worker not started
  'uploading',   -- storing the raw PDF
  'extracting',  -- ai service is running docling + Claude
  'saving',      -- writing module_contents and detail rows
  'done',
  'failed'
);

create table ingestions (
  ingestion_id uuid primary key default gen_random_uuid(),
  -- text, not uuid: 20260916000000 moved users.user_id to the Auth0
  -- subject ("auth0|..."). This migration is numbered to run after it.
  user_id      text not null references users (user_id) on delete cascade,
  workspace_id uuid not null references workspaces (workspace_id) on delete cascade,
  -- Null until the module is resolved: the uploader may not name one, in which
  -- case the module_code Claude reads off the PDF decides it.
  module_id    uuid references modules (module_id) on delete cascade,
  filename     text not null,
  storage_path text,
  status       ingestion_status not null default 'pending',
  error        text,
  -- The content row this job produced, once it succeeds.
  content_id   uuid references module_contents (content_id) on delete set null,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);

create index ingestions_user_id_idx on ingestions (user_id, created_at desc);
create index ingestions_workspace_id_idx on ingestions (workspace_id);

-- 3. Learning outcomes, extracted from course outlines.
--    status: 'pending' rows are Claude's suggestions awaiting the student's
--    tick or cross; 'confirmed' / 'dismissed' record that decision.
--    source: 'user' rows were typed by the student, not extracted.
create type outcome_status as enum ('pending', 'confirmed', 'dismissed');
create type outcome_source as enum ('ai', 'user');

create table learning_outcomes (
  outcome_id   uuid primary key default gen_random_uuid(),
  content_id   uuid not null,
  content_type content_type not null default 'course_outline'
               check (content_type = 'course_outline'),
  -- Display order within the checklist. Not unique: user-added outcomes are
  -- appended at max(position)+1 and reordering should not need a deferred
  -- constraint dance.
  position     int not null check (position > 0),
  outcome_text text not null check (length(trim(outcome_text)) > 0),
  status       outcome_status not null default 'pending',
  source       outcome_source not null default 'ai',
  created_at   timestamptz not null default now(),
  foreign key (content_id, content_type)
    references module_contents (content_id, content_type) on delete cascade
);

create index learning_outcomes_content_id_idx
  on learning_outcomes (content_id, position);

-- 4. Keep ingestions.updated_at honest so a stuck job is visible.
create or replace function touch_updated_at()
returns trigger
language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create trigger ingestions_touch_updated_at
  before update on ingestions
  for each row execute function touch_updated_at();
