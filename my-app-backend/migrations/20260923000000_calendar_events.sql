-- Calendar events: the events the app itself owns.
--
-- CalendarView shows one visible range at a time (a month, a week, a day).
--
-- NOTE: this migration originally said Google Calendar was fetched by the
-- browser and never stored here. That is not the design: see
-- 20260923000002_google_calendar.sql, which adds `source` and the integration
-- tables. The backend holds the refresh token and mirrors the student's Google
-- events into this table, so one query answers a range.
--
-- Times are timestamptz and the interval is half-open: [starts_at, ends_at).
-- An all-day event is still a real interval (midnight to midnight in the zone
-- the client sent); all_day only tells the frontend how to draw it.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260923000000_calendar_events.sql

create table calendar_events (
  event_id        uuid primary key default gen_random_uuid(),
  -- text, not uuid: 20260916000000 moved users.user_id to the Auth0
  -- subject ("auth0|..."). This migration is numbered to run after it.
  user_id         text not null references users (user_id) on delete cascade,
  -- Both optional: an event may be plain personal time. workspace_id cascades
  -- (the semester is gone, so are its events), module_id only clears itself --
  -- dropping a module should not silently delete the exam sitting in someone's
  -- calendar.
  workspace_id    uuid references workspaces (workspace_id) on delete cascade,
  module_id       uuid references modules (module_id) on delete set null,
  title           text not null check (length(trim(title)) > 0),
  description     text,
  location        text,
  starts_at       timestamptz not null,
  ends_at         timestamptz not null,
  all_day         boolean not null default false,
  -- The Google Calendar event this row is, or mirrors, when there is one.
  google_event_id text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint calendar_events_interval_check check (ends_at > starts_at)
);

-- The read every calendar paint makes: this user's events overlapping a range
-- (starts_at < range_end and ends_at > range_start), in start order.
create index calendar_events_user_range_idx
  on calendar_events (user_id, starts_at, ends_at);

create index calendar_events_workspace_id_idx
  on calendar_events (workspace_id)
  where workspace_id is not null;

-- One row per Google event per user, so a re-sync updates rather than
-- duplicates. Partial: the id is null for events that never reached Google.
create unique index calendar_events_google_event_id_idx
  on calendar_events (user_id, google_event_id)
  where google_event_id is not null;

-- Defined by 20260916000001_pdf_ingestion.sql; repeated so this migration can
-- be applied on its own.
create or replace function touch_updated_at()
returns trigger
language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create trigger calendar_events_touch_updated_at
  before update on calendar_events
  for each row execute function touch_updated_at();
