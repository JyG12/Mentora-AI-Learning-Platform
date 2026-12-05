-- What a student can make their own: each module's icon (its colour is
-- already modules.color) and the mascot beside the greeting on Home.
--
-- modules.icon:  a name from routes/classrooms.py MODULE_ICONS; null is the
--                default screen icon.
-- users.mascot:  "<mascot>:<colour>" from auth.py MASCOTS / MASCOT_COLORS,
--                e.g. "lion:teal"; null is the default orb on lime.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261015000000_customisation.sql
-- or paste it into the Supabase SQL Editor. Safe to re-run.

begin;

alter table modules add column if not exists icon text
  check (icon is null or icon ~ '^[a-z-]{1,24}$');

alter table users add column if not exists mascot text
  check (mascot is null or mascot ~ '^[a-z-]{1,24}:[a-z-]{1,24}$');

commit;
