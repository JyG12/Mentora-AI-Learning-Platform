-- Singapore public holidays, refreshed by the backend from data.gov.sg.
--
-- The Ministry of Manpower publishes every year's holidays on data.gov.sg,
-- observed (replacement) days included. public_holidays.py copies them here
-- at most once a week when the calendar is read, so new years appear by
-- themselves. Unlike academic_holidays (from the NTU calendar PDF, term time
-- only) this covers every day of the year, Christmas and New Year included.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261014000000_public_holidays.sql
-- Safe to re-run.

begin;

create table if not exists public_holidays (
  holiday_date date not null,
  name         text not null check (length(trim(name)) > 0),
  source       text not null,
  fetched_at   timestamptz not null default now(),
  primary key (holiday_date, name)
);

-- Backend-only, like the rest: the secret key bypasses RLS.
alter table public_holidays enable row level security;

commit;
