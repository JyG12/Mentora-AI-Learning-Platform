-- Week progress: has the student done each teaching week's quiz well?
--
-- topic_mastery blends quiz answers with teach-back, so it cannot say whether
-- the quiz alone was passed, and user_week_mastery counts flashcards and
-- worked problems too. These two views are the quiz on its own:
--
--   user_week_quiz         latest attempt per MCQ, per student, module and week
--   module_week_questions  how many MCQs each week of a module has
--
-- progress.py reads both to tick weeks off and to say which are behind.
-- Read-only and additive: nothing that exists is changed.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261013000000_week_progress.sql
-- Safe to re-run. Needs 20260923000000_course_plan.sql first.

begin;

-- security_invoker: the tables' RLS applies to anyone but the backend's
-- secret key, which is the only reader.
create or replace view user_week_quiz with (security_invoker = true) as
  with latest as (
    select distinct on (a.user_id, a.question_id)
      a.user_id, q.module_id, q.teaching_week, a.score
    from attempts a
    join questions q on q.question_id = a.question_id
    where q.kind = 'mcq' and q.teaching_week is not null
    order by a.user_id, a.question_id, a.answered_at desc, a.attempt_id desc
  )
  select user_id, module_id, teaching_week,
         count(*)             as attempted,
         round(avg(score), 2) as score
  from latest
  group by user_id, module_id, teaching_week;

create or replace view module_week_questions with (security_invoker = true) as
  select module_id, teaching_week, count(*) as mcq
  from questions
  where kind = 'mcq' and teaching_week is not null
  group by module_id, teaching_week;

notify pgrst, 'reload schema';

commit;
