-- Classrooms: make the modules tables carry what the frontend's classroom
-- views show and edit, so a classroom is a modules row and nothing lives
-- only in the browser any more.
--
--   modules            + name, color, last_accessed_at   (the folder card)
--   learning_outcomes  keyed by module, + completed      (the Outcomes tab)
--   module_contents    + excerpt, topics                 (Materials tab, Protege context)
--   documents          + page_count                      (the file row's "N pages")
--   questions          already holds the deck (mcq / flashcard / short answer)
--
-- Read and written by routes/classrooms.py, which the pages call through the
-- Flask backend (Bearer token, secret-key client, every query scoped to the
-- caller) in the same way as /api/dashboard.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260923000100_classrooms.sql
-- Safe to re-run. Needs 20260916000001_pdf_ingestion.sql (learning_outcomes)
-- and 20260915000200_documents_chunks.sql (documents) first.

begin;

-- 1. A module is a classroom. module_code stays the unique key inside a
--    workspace; name is the display title (falls back to the code when null),
--    color the folder colour, last_accessed_at drives the "Last accessed"
--    ordering on the classrooms page.
alter table modules
  add column if not exists name             text,
  add column if not exists color            text check (color ~ '^#[0-9a-fA-F]{6}$'),
  add column if not exists last_accessed_at timestamptz;

create index if not exists modules_last_accessed_idx
  on modules (workspace_id, last_accessed_at desc nulls last);

-- 2. Learning outcomes belong to the classroom, not only to one course
--    outline upload: the student adds and ticks them per module, and there
--    may be no outline at all. content_id stays as the optional provenance
--    (which upload the outcome was extracted from). completed is the tick.
alter table learning_outcomes
  add column if not exists module_id uuid references modules (module_id) on delete cascade,
  add column if not exists completed boolean not null default false;

update learning_outcomes lo
   set module_id = mc.module_id
  from module_contents mc
 where mc.content_id = lo.content_id
   and lo.module_id is null;

alter table learning_outcomes alter column content_id drop not null;
-- The composite FK (content_id, content_type) is MATCH SIMPLE, so a null
-- content_id is simply not checked; content_type keeps its default.
alter table learning_outcomes alter column module_id set not null;

create index if not exists learning_outcomes_module_id_idx
  on learning_outcomes (module_id, position);

-- 3. What the pages read back from an upload without pulling the whole
--    markdown: the first 6000 characters (Protege's chat grounding and the
--    re-synthesis source) and the topics the deck was built around.
alter table module_contents
  add column if not exists excerpt text generated always as (left(body, 6000)) stored,
  add column if not exists topics  text[] not null default '{}';

-- 4. Page count from the extractor, shown on the material's row.
alter table documents
  add column if not exists page_count int check (page_count >= 0);

commit;
