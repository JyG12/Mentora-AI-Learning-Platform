-- Protege Mode: the teach-back sessions where the STUDENT teaches the AI.
--
-- The charter's protege effect. A session is one topic taught by one student
-- to two agents (a curious student agent and an invigilator), and the
-- invigilator's score is a mastery signal exactly like an Evaluation attempt:
--
--   Evaluation Mode -> attempts          -> user_week_mastery
--   Protege Mode    -> protege_sessions  -> topic_mastery
--
-- topic_mastery unions the two so "how well does this student know this
-- module and week" has a single answer, whichever mode produced it. That is
-- what picks the topic to resurface in a later session, which is the
-- charter's spaced-repetition mechanism.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260923000200_protege_sessions.sql
-- Safe to re-run. Needs 20260923000000_course_plan.sql first.

begin;

do $$ begin
  create type protege_status as enum ('active', 'complete', 'abandoned');
exception when duplicate_object then null; end $$;

create table if not exists protege_sessions (
  session_id    uuid primary key default gen_random_uuid(),
  user_id       text not null references users (user_id) on delete cascade,
  module_id     uuid not null references modules (module_id) on delete cascade,
  -- What was taught. teaching_week ties it to the plan when it is known, so a
  -- session counts towards the same week as that week's quiz.
  topic         text not null check (length(trim(topic)) > 0),
  teaching_week int check (teaching_week between 1 and 13),
  -- The turns, [{role: 'user'|'assistant', content}], the student's own words.
  transcript    jsonb not null default '[]'::jsonb,
  -- The invigilator's latest verdict. 0..1 like attempts.score, so the two
  -- average together.
  understanding numeric(3, 2) check (understanding between 0 and 1),
  gaps          text[] not null default '{}',
  inaccuracies  text[] not null default '{}',
  feedback      text,
  status        protege_status not null default 'active',
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);

create index if not exists protege_sessions_user_idx
  on protege_sessions (user_id, module_id, created_at desc);
-- One active session per student per module: resuming beats starting over.
create unique index if not exists protege_sessions_one_active_idx
  on protege_sessions (user_id, module_id) where status = 'active';

drop trigger if exists protege_sessions_touch_updated_at on protege_sessions;
create trigger protege_sessions_touch_updated_at before update on protege_sessions
  for each row execute function touch_updated_at();

-- Mastery from both modes, per student, module and week. Evaluation rows come
-- from user_week_mastery (latest attempt per question, averaged); Protege rows
-- are one per completed session. Averaging the two means teaching a topic well
-- lifts mastery the same way answering its questions well does.
create or replace view topic_mastery as
  with evaluation as (
    select user_id, module_id, teaching_week,
           mastery::numeric as score,
           questions_attempted as items,
           'evaluation'::text as source
    from user_week_mastery
  ),
  teaching as (
    select user_id, module_id, teaching_week,
           avg(understanding)::numeric as score,
           count(*)::bigint as items,
           'protege'::text as source
    from protege_sessions
    where status = 'complete' and understanding is not null
    group by user_id, module_id, teaching_week
  ),
  -- not "both": that is a reserved word (trim(both ...)).
  combined as (select * from evaluation union all select * from teaching)
  select user_id, module_id, teaching_week,
         round(avg(score), 2)                       as mastery,
         sum(items)                                 as items,
         array_agg(distinct source order by source) as sources
  from combined
  group by user_id, module_id, teaching_week;

alter table protege_sessions enable row level security;

commit;
