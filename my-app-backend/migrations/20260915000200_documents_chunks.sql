-- Documents, extractions and chunks: the tables storage.py (max) and the
-- chunk pipeline (walter, 20260916000000_chunk_pipeline.sql) were written
-- against. This is the "Person 1" schema both of them assumed.
--
--   module_contents (existing)  one row per uploaded course document
--     -> documents              the uploaded file itself (original not stored yet)
--       -> document_extractions what the extractor produced, as page/block JSON
--         -> chunks             embedded passages for retrieval (vector(768))
--
-- Apply order (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260915000200_documents_chunks.sql
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260916000000_chunk_pipeline.sql
--
-- Safe to re-run: everything is "if not exists".

begin;
create extension if not exists vector with schema extensions;
set local search_path = public, extensions;

create table if not exists documents (
  document_id       uuid primary key default gen_random_uuid(),
  content_id        uuid not null references module_contents (content_id) on delete cascade,
  -- Where the original lives once it is kept (storage.py); null while only
  -- the extracted text is stored.
  storage_bucket    text,
  storage_path      text,
  original_filename text not null,
  mime_type         text,
  size_bytes        bigint check (size_bytes >= 0),
  retain_original   boolean not null default true,
  -- Auth0 subject of the uploader (users.user_id). No FK: this migration may
  -- run before users.user_id is retyped by 20260916000000_users_auth0.sql.
  uploaded_by       text,
  cleanup_eligible_at timestamptz,
  created_at        timestamptz not null default now()
);
create index if not exists documents_content_id_idx on documents (content_id);

do $$ begin
  create type extraction_status as enum ('pending', 'running', 'succeeded', 'failed');
exception when duplicate_object then null; end $$;

create table if not exists document_extractions (
  extraction_id uuid primary key default gen_random_uuid(),
  document_id   uuid not null references documents (document_id) on delete cascade,
  extractor     text not null,                  -- 'gemini' | 'ai-service'
  status        extraction_status not null default 'pending',
  -- The version search reads from. At most one per document.
  is_active     boolean not null default false,
  -- Page/block JSON (chunking.markdown_to_payload). Large payloads move to
  -- the extractions bucket and leave payload_uri instead (storage.py).
  payload       jsonb,
  payload_uri   text,
  error         text,
  created_at    timestamptz not null default now(),
  completed_at  timestamptz
);
create index if not exists document_extractions_document_id_idx on document_extractions (document_id);
create unique index if not exists document_extractions_one_active_idx
  on document_extractions (document_id) where is_active;

create table if not exists chunks (
  chunk_id         uuid primary key default gen_random_uuid(),
  document_id      uuid not null references documents (document_id) on delete cascade,
  extraction_id    uuid not null references document_extractions (extraction_id) on delete cascade,
  position         int not null check (position >= 0),
  text             text not null check (length(text) > 0),
  embedding        vector(768),
  source_block_ids text[] not null default '{}',
  chunker_version  text not null,
  token_count      int not null check (token_count >= 0),
  created_at       timestamptz not null default now(),
  unique (extraction_id, position)
);
create index if not exists chunks_document_id_idx on chunks (document_id);

-- Auth is Auth0, so browser roles never read these; the backend uses the
-- secret key (service_role). Lock the tables down to be explicit.
alter table documents enable row level security;
alter table document_extractions enable row level security;
alter table chunks enable row level security;
commit;
