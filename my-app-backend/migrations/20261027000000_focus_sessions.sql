-- Focus sessions: every block of the top bar's focus timer.
--
-- One row per block. The server keeps the time, not the browser: a running
-- block has resumed_at (when its current stretch began) and banks the
-- stretch into focused_seconds when it is paused or ended, so a reload or a
-- closed tab never loses it and the client cannot make a block longer.
--
--   status  running   counting now (resumed_at set)
--           paused    stopped part-way (resumed_at null)
--           completed ran its full planned length: earns the mascot's XP
--           abandoned given up part-way: its minutes still count as study
--
-- A student has at most one block that is running or paused at a time.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261027000000_focus_sessions.sql
-- Safe to re-run.

begin;

create table if not exists focus_sessions (
  session_id      uuid primary key default gen_random_uuid(),
  user_id         text not null references users (user_id) on delete cascade on update cascade,
  module_id       uuid references modules (module_id) on delete set null,
  planned_minutes integer not null check (planned_minutes between 1 and 180),
  status          text not null default 'running'
                  check (status in ('running', 'paused', 'completed', 'abandoned')),
  started_at      timestamptz not null default now(),
  resumed_at      timestamptz,
  focused_seconds integer not null default 0 check (focused_seconds >= 0),
  ended_at        timestamptz,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

create unique index if not exists focus_sessions_one_live_idx
  on focus_sessions (user_id)
  where status in ('running', 'paused');

create index if not exists focus_sessions_user_started_idx
  on focus_sessions (user_id, started_at);

commit;
