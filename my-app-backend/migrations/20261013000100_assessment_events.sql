-- Ties a calendar event to the assessment it marks, so a date changed in
-- either place reaches the other. Until now a marker was matched to its
-- assessment by title, which broke as soon as either was renamed.
--
-- Null for every ordinary event and for anything mirrored from Google. "set
-- null" rather than cascade: the backend removes a marker itself, so Google
-- hears about it too.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261013000100_assessment_events.sql
-- Safe to re-run. Needs 20260923000000_course_plan.sql and 20260923000002_google_calendar.sql.

begin;

alter table calendar_events
  add column if not exists assessment_id uuid references assessments (assessment_id) on delete set null;

-- One event per assessment.
create unique index if not exists calendar_events_assessment_id_idx
  on calendar_events (assessment_id) where assessment_id is not null;

-- Link the markers already on calendars (title = "<module code> <name>").
-- Anything this misses is linked by the next plan save (routes/schedule.py).
with pairs as (
  select distinct on (a.assessment_id) e.event_id, a.assessment_id
  from calendar_events e
  join modules m on m.module_id = e.module_id
  join assessments a on a.module_id = e.module_id
  where e.assessment_id is null and e.source = 'app' and e.all_day
    and e.type <> 'Revision' and e.description like '%[protege-plan]%'
    and lower(e.title) = lower(left(m.module_code || ' ' || a.name, 200))
    and not exists (select 1 from calendar_events x where x.assessment_id = a.assessment_id)
  order by a.assessment_id, e.created_at
),
once as (
  select distinct on (event_id) event_id, assessment_id from pairs order by event_id, assessment_id
)
update calendar_events e set assessment_id = once.assessment_id
from once where e.event_id = once.event_id;

notify pgrst, 'reload schema';

commit;
