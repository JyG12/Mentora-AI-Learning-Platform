-- Calendar event colour: the thirteen colours Google Calendar offers for a
-- calendar but not for an event, on top of the eleven it offers for both.
--
-- '1' to '11' stay Google's own event colorIds. '12' to '24' are ours
-- (Radicchio, Cherry Blossom, Pumpkin, Mango, Pistachio, Avocado, Eucalyptus,
-- Cobalt, Citron, Wisteria, Amethyst, Birch, Cocoa): Google's API refuses them
-- on an event, so google_calendar.py sends the nearest of the eleven instead
-- and the exact colour lives only in this column.
--
-- Safe to re-run. Every existing row already passes the wider check.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261013000000_calendar_event_color_24.sql

alter table calendar_events
  drop constraint if exists calendar_events_color_id_check;

alter table calendar_events
  add constraint calendar_events_color_id_check
    check (color_id in (
      '1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12',
      '13', '14', '15', '16', '17', '18', '19', '20', '21', '22', '23', '24'
    ));
