-- Finished quizzes: one row per Evaluation quiz the student completed.
--
-- attempts records single answers and cannot say which quiz they belonged
-- to, so "which quizzes have I done, and how did they go" had no answer. A
-- quiz now has a set length and ends, and the browser writes this row once,
-- at the end, with the score: an abandoned quiz leaves nothing behind.
--
-- It also feeds the weekly to-do notifications: a taught week with no
-- finished quiz covering it is a quiz still to do.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261007000000_quiz_sessions.sql
-- Safe to re-run.

begin;

create table if not exists quiz_sessions (
  session_id  uuid primary key default gen_random_uuid(),
  user_id     text not null references users (user_id) on delete cascade,
  module_id   uuid not null references modules (module_id) on delete cascade,
  mode        text not null default 'quiz',
  -- The weeks the quiz drew from; null when it mixed in unassigned questions
  -- only, or prepared for an assessment without a week.
  week_from   int check (week_from between 1 and 13),
  week_to     int check (week_to between 1 and 13),
  -- What the Evaluation tab showed, e.g. "Weeks 3–5" or "Prep: Midterm".
  label       text,
  total       int not null check (total > 0),
  correct     int not null check (correct between 0 and total),
  started_at  timestamptz,
  finished_at timestamptz not null default now()
);

create index if not exists quiz_sessions_user_idx
  on quiz_sessions (user_id, module_id, finished_at desc);

-- Only the backend's secret-key client reads and writes it.
alter table quiz_sessions enable row level security;

commit;
