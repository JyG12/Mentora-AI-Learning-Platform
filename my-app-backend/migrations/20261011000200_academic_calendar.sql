-- The school's academic calendar: which dates are Week 1, Recess Week, exams.
--
--   NTU academic calendar (once a year, by an admin: POST /api/academic-calendar)
--     -> academic_semesters  one row per semester ("AY2026/2027 Semester 1")
--     -> academic_weeks      Week 0/1..13, Recess, Revision, Exam weeks with dates
--     -> academic_holidays   public holidays that fall in term
--
-- Every NTU student has the same calendar, so it is stored once, not per
-- workspace. The calendar page reads it to say which week a day falls in
-- ("5-11 Oct 2026 is Week 8 of AY26/27 S1").
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261011000200_academic_calendar.sql
-- Safe to re-run.

begin;

do $$ begin
  create type academic_week_type as enum ('orientation', 'teaching', 'recess', 'revision', 'exam');
exception when duplicate_object then null; end $$;

create table if not exists academic_semesters (
  semester_id     uuid primary key default gen_random_uuid(),
  institution     text not null default 'NTU',
  academic_year   text not null check (length(trim(academic_year)) > 0),  -- '2026/2027'
  name            text not null check (length(trim(name)) > 0),           -- 'Semester 1'
  start_date      date not null,
  end_date        date not null,
  source_filename text,
  uploaded_by     text references users (user_id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (institution, academic_year, name),
  check (end_date >= start_date)
);

-- One row per week of term. teaching_week is 0 for an orientation week the
-- calendar numbers "Week 0", 1-13 for teaching weeks, null otherwise.
create table if not exists academic_weeks (
  semester_id   uuid not null references academic_semesters (semester_id) on delete cascade,
  position      int  not null check (position >= 1),
  week_type     academic_week_type not null,
  teaching_week int check (teaching_week between 0 and 13),
  label         text not null,
  start_date    date not null,
  end_date      date not null,
  primary key (semester_id, position),
  check (end_date >= start_date),
  check (teaching_week is null or week_type in ('teaching', 'orientation'))
);
create unique index if not exists academic_weeks_teaching_idx
  on academic_weeks (semester_id, teaching_week)
  where teaching_week is not null;

create table if not exists academic_holidays (
  holiday_id   uuid primary key default gen_random_uuid(),
  semester_id  uuid not null references academic_semesters (semester_id) on delete cascade,
  name         text not null check (length(trim(name)) > 0),
  holiday_date date not null,
  unique (semester_id, holiday_date, name)
);

drop trigger if exists academic_semesters_touch_updated_at on academic_semesters;
create trigger academic_semesters_touch_updated_at before update on academic_semesters
  for each row execute function touch_updated_at();

-- Backend-only, like the rest: the secret key bypasses RLS.
alter table academic_semesters enable row level security;
alter table academic_weeks enable row level security;
alter table academic_holidays enable row level security;

commit;
