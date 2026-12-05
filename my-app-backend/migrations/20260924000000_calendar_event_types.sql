-- Calendar event types: "Tutor" becomes "Tutorial", and "Quiz" and
-- "Deadline" are added, to match the Type drop-down in the event dialog.
--
-- Renaming the value keeps every stored Tutor event, now read back as a
-- Tutorial; no rows are rewritten. The backend still accepts "Tutor" from a
-- frontend deployed before this change and stores it as "Tutorial".
--
-- Not wrapped in a transaction: a value added with ADD VALUE cannot be used
-- in the transaction that added it, and nothing here needs to be atomic --
-- each statement is safe to re-run on its own.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260924000000_calendar_event_types.sql

do $$
begin
  if exists (
    select 1 from pg_enum e join pg_type t on t.oid = e.enumtypid
    where t.typname = 'calendar_event_type' and e.enumlabel = 'Tutor'
  ) then
    alter type calendar_event_type rename value 'Tutor' to 'Tutorial';
  end if;
end $$;

alter type calendar_event_type add value if not exists 'Quiz';
alter type calendar_event_type add value if not exists 'Deadline';
