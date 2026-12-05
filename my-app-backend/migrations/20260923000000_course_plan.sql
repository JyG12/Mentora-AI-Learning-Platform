-- Course plan, summaries and the question bank: the whiteboard design.
--
--   file drop -> syllabus     -> module_weeks (13 rows/module) + assessments + learning_outcomes
--             -> lecture notes / tutorials / past papers -> module_contents.summary,
--                week_number, question_types; matched to a module_weeks row
--   quizzes and Protege      -> questions (bank) -> attempts (per student) -> user_week_mastery
--
-- Keys are module + teaching week, not the syllabus content id: re-uploading
-- the outline must not orphan the plan. Summaries stay on the content row and
-- are joined by week, never copied into the plan. Calendar dates come from
-- semester_weeks (workspace start date + teaching week); users confirm rather
-- than type them.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260923000000_course_plan.sql
-- Safe to re-run.

begin;

-- 1. The weekly plan (whiteboard "Table 2"), one row per teaching week.
--    lecture_topic / tutorial_topic are filled by AI from the syllabus and
--    editable by the student; confirmed records that they checked the row.
--    lecture_content_id / tutorial_content_id point at the upload for that
--    week once one is matched, which is where the summaries live.
create table if not exists module_weeks (
  module_id           uuid not null references modules (module_id) on delete cascade,
  teaching_week       int  not null check (teaching_week between 1 and 13),
  lecture_topic       text,
  tutorial_topic      text,
  lecture_content_id  uuid references module_contents (content_id) on delete set null,
  tutorial_content_id uuid references module_contents (content_id) on delete set null,
  -- The syllabus upload this row came from ("Table 1a"); null when typed by hand.
  source_content_id   uuid references module_contents (content_id) on delete set null,
  confirmed           boolean not null default false,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  primary key (module_id, teaching_week)
);

-- 2. The assessment schedule from the syllabus. A week can have several
--    (quiz + tutorial due + midterm), so this is a list, not a column on
--    module_weeks. due_date is null until the student confirms the exact
--    day; the week gives the calendar range via semester_weeks.
do $$ begin
  create type assessment_kind as enum ('quiz', 'midterm', 'final', 'assignment', 'project', 'tutorial', 'other');
exception when duplicate_object then null; end $$;

create table if not exists assessments (
  assessment_id     uuid primary key default gen_random_uuid(),
  module_id         uuid not null references modules (module_id) on delete cascade,
  name              text not null check (length(trim(name)) > 0),
  kind              assessment_kind not null default 'other',
  teaching_week     int check (teaching_week between 1 and 13),
  due_date          date,
  weight_percent    numeric(5, 2) check (weight_percent between 0 and 100),
  -- The uploaded paper for this assessment (a quiz/midterm/final content row), once there is one.
  content_id        uuid references module_contents (content_id) on delete set null,
  source_content_id uuid references module_contents (content_id) on delete set null,
  confirmed         boolean not null default false,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
create index if not exists assessments_module_id_idx on assessments (module_id, teaching_week);

-- 3. What AI reads off every upload, kept on the content row.
--    summary: the lecture / tutorial / past-paper summary from the whiteboard.
--    question_types / question_trends: for tutorials and past papers ("Table 1b"),
--    what the questions look like, so quizzes can be set in the same style.
--    week_number already exists; week_confirmed says the student agreed with
--    the week AI guessed.
alter table module_contents
  add column if not exists summary          text,
  add column if not exists question_types   text[] not null default '{}',
  add column if not exists question_trends  text,
  add column if not exists week_confirmed   boolean not null default false;

-- Outcomes were keyed to the outline only; tie each to a week when known.
alter table learning_outcomes
  add column if not exists teaching_week int check (teaching_week between 1 and 13);

-- 4. The question bank: everything generated for a module, so quizzes survive
--    a refresh and results can be tracked. options/answer/keywords match the
--    frontend's deck shape (mcq / flashcard / short answer).
do $$ begin
  create type question_kind as enum ('mcq', 'flashcard', 'short_answer');
exception when duplicate_object then null; end $$;
do $$ begin
  create type question_source as enum ('ai', 'user');
exception when duplicate_object then null; end $$;

create table if not exists questions (
  question_id   uuid primary key default gen_random_uuid(),
  module_id     uuid not null references modules (module_id) on delete cascade,
  -- Where it was generated from and which week / outcome it tests, when known.
  content_id    uuid references module_contents (content_id) on delete set null,
  teaching_week int check (teaching_week between 1 and 13),
  outcome_id    uuid references learning_outcomes (outcome_id) on delete set null,
  kind          question_kind not null,
  prompt        text not null check (length(trim(prompt)) > 0),
  options       text[] not null default '{}',   -- mcq: the four choices
  answer        text not null,                  -- mcq: index into options; others: the answer / model answer
  explanation   text,
  keywords      text[] not null default '{}',   -- short answer: what a good answer contains
  source        question_source not null default 'ai',
  created_at    timestamptz not null default now()
);
create index if not exists questions_module_id_idx on questions (module_id, teaching_week);
create index if not exists questions_content_id_idx on questions (content_id);

-- 5. Every answer a student gives. score is 0..1 (mcq right/wrong, short
--    answer keyword coverage, flashcard self-rating) so mastery can be one
--    average regardless of kind.
create table if not exists attempts (
  attempt_id  uuid primary key default gen_random_uuid(),
  user_id     text not null references users (user_id) on delete cascade,
  question_id uuid not null references questions (question_id) on delete cascade,
  answer      text,
  score       numeric(3, 2) not null check (score between 0 and 1),
  mode        text,  -- 'quiz' | 'flashcards' | 'protege' | ...
  -- clock_timestamp, not now(): two answers in one transaction must still order.
  answered_at timestamptz not null default clock_timestamp()
);
alter table attempts alter column answered_at set default clock_timestamp();
create index if not exists attempts_user_question_idx on attempts (user_id, question_id, answered_at desc);

-- 6. How far a student understands each week: latest attempt per question,
--    averaged per module and week. Weeks with no attempts do not appear.
create or replace view user_week_mastery as
  with latest as (
    select distinct on (a.user_id, a.question_id)
      a.user_id, a.question_id, a.score, q.module_id, q.teaching_week, q.outcome_id
    from attempts a
    join questions q on q.question_id = a.question_id
    order by a.user_id, a.question_id, a.answered_at desc, a.attempt_id desc
  )
  select user_id, module_id, teaching_week,
         count(*)                 as questions_attempted,
         round(avg(score), 2)     as mastery,
         count(*) filter (where score >= 0.8) as mastered
  from latest
  group by user_id, module_id, teaching_week;

-- 7. Keep updated_at honest on the editable tables (touch_updated_at comes
--    from 20260916000001_pdf_ingestion.sql).
create or replace function touch_updated_at()
returns trigger language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end;
$$;
drop trigger if exists module_weeks_touch_updated_at on module_weeks;
create trigger module_weeks_touch_updated_at before update on module_weeks
  for each row execute function touch_updated_at();
drop trigger if exists assessments_touch_updated_at on assessments;
create trigger assessments_touch_updated_at before update on assessments
  for each row execute function touch_updated_at();

-- Backend-only, like the rest: the secret key bypasses RLS.
alter table module_weeks enable row level security;
alter table assessments enable row level security;
alter table questions enable row level security;
alter table attempts enable row level security;

commit;
