-- Repeating calendar events, and classes imported from an NTU STARS timetable.
--
-- calendar_events.recurrence : null for a one-off event. Otherwise how it
--                              repeats (recurrence.py):
--                              {freq, interval, until, tz, exceptions}.
--                              starts_at/ends_at stay the FIRST occurrence;
--                              the API expands the rest per range read.
-- calendar_events.origin     : what made the event, when it was not the
--                              student by hand. 'timetable' is a class from
--                              Import timetable, so importing again replaces
--                              those and nothing else.
-- calendar_event_type 'Lab'  : STARS lists labs apart from tutorials.
--
-- Not wrapped in a transaction: a value added with ADD VALUE cannot be used
-- in the transaction that added it. Every statement is safe to re-run.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261022000000_repeating_events.sql

alter type calendar_event_type add value if not exists 'Lab';

alter table calendar_events add column if not exists recurrence jsonb;
alter table calendar_events add column if not exists origin text;

do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'calendar_events_origin_check'
  ) then
    alter table calendar_events
      add constraint calendar_events_origin_check check (origin in ('timetable'));
  end if;
end $$;

-- A repeating event is found by its first occurrence alone, which can be
-- months before the window being read.
create index if not exists calendar_events_repeating_idx
  on calendar_events (user_id, starts_at)
  where recurrence is not null;
