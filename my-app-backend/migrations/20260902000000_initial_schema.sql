-- Foundational schema: User -> Workspace -> Module -> Module Content
-- Run this in the Supabase SQL Editor (or via supabase db push).

create extension if not exists "pgcrypto";

-- Content categories from the whiteboard (course outline, lecture notes,
-- tutorials, quizzes, midterms, finals).
create type content_type as enum (
  'course_outline',
  'lecture_notes',
  'tutorial',
  'quiz',
  'midterm',
  'final'
);

-- Users. If you adopt Supabase Auth later, point id at auth.users(id)
-- instead of generating it here.
create table users (
  user_id    uuid primary key default gen_random_uuid(),
  user_email text not null unique,
  created_at timestamptz not null default now()
);

-- Workspaces: one per semester per user (e.g. "Sem 1", "Sem 2").
create table workspaces (
  workspace_id uuid primary key default gen_random_uuid(),
  user_id      uuid not null references users (user_id) on delete cascade,
  name         text not null,
  semester     text not null,
  created_at   timestamptz not null default now(),
  unique (user_id, name)
);

-- Modules inside a workspace (e.g. CS1010).
create table modules (
  module_id    uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references workspaces (workspace_id) on delete cascade,
  module_code  text not null,
  created_at   timestamptz not null default now(),
  unique (workspace_id, module_code)
);

-- Content belonging to a module. week_number applies to weekly items
-- (lecture notes week 4, tutorial week 1, ...); null for one-off items
-- like the course outline or finals.
create table module_contents (
  content_id   uuid primary key default gen_random_uuid(),
  module_id    uuid not null references modules (module_id) on delete cascade,
  content_type content_type not null,
  title        text not null,
  body         text,
  file_url     text,
  week_number  int check (week_number > 0),
  created_at   timestamptz not null default now()
);

create index workspaces_user_id_idx on workspaces (user_id);
create index modules_workspace_id_idx on modules (workspace_id);
create index module_contents_module_id_idx on module_contents (module_id);
create index module_contents_type_idx on module_contents (module_id, content_type);
