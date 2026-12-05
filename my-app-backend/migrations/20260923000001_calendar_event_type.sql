-- Calendar event type: the label CalendarView colours each chip and dot by.
--
-- Without it an event created as an Exam reads back as a Lecture after a
-- reload, because the API had nowhere to keep the distinction.
--
-- An enum to match content_type and the other category columns in this schema.
-- Adding a label later is:
--   alter type calendar_event_type add value 'Workshop';
-- (Postgres only appends; removing one needs a new type and a column swap, so
-- the frontend's four labels are the contract here.)
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260923000001_calendar_event_type.sql

create type calendar_event_type as enum ('Lecture', 'Exam', 'Revision', 'Tutor');

-- Default matches the frontend's own fallback, so rows written before this
-- migration read back the way the UI already draws them.
alter table calendar_events
  add column type calendar_event_type not null default 'Lecture';
