-- An upload can cover a range of weeks ("Tutorials 1 - 7"), and the topics a
-- deck reads out of it each belong to one week of that range.
--
--   week_number  first week covered (unchanged meaning)
--   week_to      last week covered; null when the upload is one week
--   topic_weeks  one entry per module_contents.topics item: its teaching week
--                or null, as the deck synthesiser tagged it against the plan
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261004000100_content_week_range.sql

alter table module_contents
  add column if not exists week_to int check (week_to between 1 and 13),
  add column if not exists topic_weeks jsonb not null default '[]'::jsonb;
