-- Google Calendar, owned by the backend.
--
-- Supersedes the note in 20260923000000_calendar_events.sql that said Google
-- events are fetched by the browser and never stored. They are not: the
-- browser cannot hold a refresh token, so the student would re-consent about
-- hourly and nothing would sync with the page shut. The backend holds the
-- refresh token and mirrors the student's Google events into calendar_events,
-- so GET /api/calendar/events can answer with one merged list.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260923000002_google_calendar.sql

-- 1. Where an event came from.
--    'app'    -- created in our app. We authored it, so we may edit or delete
--                it, in our database and on Google.
--    'google' -- imported from the student's Google Calendar. Read-only: the
--                scope would let us edit anything on their calendar, and a bug
--                of ours must not be able to delete an exam that came from the
--                school's feed.
create type calendar_event_source as enum ('app', 'google');

alter table calendar_events
  add column source calendar_event_source not null default 'app';

-- Imported events are reconciled per range on every poll, which means deleting
-- the mirrors Google no longer returns; this is the index that read walks.
create index calendar_events_source_idx
  on calendar_events (user_id, source, starts_at);

-- 2. One row per student who has connected Google.
--    Tokens are encrypted at rest with Fernet (GOOGLE_TOKEN_ENCRYPTION_KEY);
--    the column holds ciphertext, never a usable token. Reached only with the
--    Supabase secret key, like the rest of the app under Auth0.
create table google_integrations (
  -- One Google account per student, so the user id is the key.
  user_id                  text primary key references users (user_id) on delete cascade,
  refresh_token_encrypted  text not null,
  -- Cached so a range fetch does not spend a refresh round trip every time.
  access_token_encrypted   text,
  access_token_expires_at  timestamptz,
  scopes                   text not null,
  google_email             text,
  -- The student's Google calendar timezone, read at connect time. Writes must
  -- name a zone explicitly rather than send a naive datetime, and this is it.
  calendar_timezone        text,
  -- Reserved: the Calendar API refuses syncToken together with timeMin/timeMax,
  -- so range polling cannot use one. See the README.
  sync_token               text,
  -- Cleared when Google reports invalid_grant (the student revoked access from
  -- their own Google settings). The row stays so the UI can say so.
  disconnected_at          timestamptz,
  connected_at             timestamptz not null default now(),
  updated_at               timestamptz not null default now()
);

-- 3. In-flight OAuth authorisations.
--    The callback is a top-level browser GET with no Authorization header, so
--    `state` is the only thing tying the grant to a user. It is signed (HS256)
--    and carries this row's id; the row holds the PKCE verifier, enforces the
--    single use, and is what makes a replayed callback fail.
create table google_oauth_states (
  state_id      uuid primary key default gen_random_uuid(),
  user_id       text not null references users (user_id) on delete cascade,
  code_verifier text not null,
  -- Checked against ALLOWED_RETURN_ORIGINS when it is stored AND again before
  -- the redirect, so this table cannot become an open redirect.
  return_to     text not null,
  expires_at    timestamptz not null,
  -- Set the moment the callback claims it: a second attempt finds it non-null
  -- and is refused.
  used_at       timestamptz,
  created_at    timestamptz not null default now()
);

create index google_oauth_states_expires_at_idx on google_oauth_states (expires_at);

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

create trigger google_integrations_touch_updated_at
  before update on google_integrations
  for each row execute function touch_updated_at();
