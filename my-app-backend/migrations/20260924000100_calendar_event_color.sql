-- Calendar event colour, as a setting of its own rather than a consequence of
-- the event's type.
--
-- Stored as Google Calendar's own colorId, '1' to '11', because those are the
-- only colours Google can show an event in and the column syncs with Google
-- both ways. Null is the calendar's default colour, which is what every
-- existing row starts as; events already coloured in Google pick theirs up on
-- the next poll.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260924000100_calendar_event_color.sql

alter table calendar_events
  add column if not exists color_id text
  constraint calendar_events_color_id_check
    check (color_id in ('1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11'));
