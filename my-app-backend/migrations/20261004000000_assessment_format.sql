-- How an assessment is run and graded ("MCQ, closed book, 1 hour", "group
-- report, rubric on NTULearn"), read off the course outline or a lecture that
-- describes it. Evaluation uses it to set the quiz in the same form.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261004000000_assessment_format.sql

alter table assessments add column if not exists format text;
