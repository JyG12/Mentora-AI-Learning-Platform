-- Semester week calendar: 13 teaching weeks, a recess week after week 7,
-- and 3 finals weeks after week 13 (17 calendar weeks per workspace).
-- Every new workspace gets this structure automatically via trigger, so
-- content can be filtered by week with recess/finals positioned correctly.

create type week_type as enum ('teaching', 'recess', 'finals');

-- Optional semester start date (the Monday of Week 1); when set, each
-- calendar week gets concrete dates.
alter table workspaces add column start_date date;

create table semester_weeks (
  week_id       uuid primary key default gen_random_uuid(),
  workspace_id  uuid not null references workspaces (workspace_id) on delete cascade,
  position      int  not null check (position between 1 and 17),
  week_type     week_type not null,
  teaching_week int check (teaching_week between 1 and 13),
  label         text not null,
  start_date    date,
  end_date      date,
  unique (workspace_id, position),
  -- teaching weeks carry a week number; recess/finals weeks never do
  check ((week_type = 'teaching') = (teaching_week is not null))
);

create unique index semester_weeks_teaching_idx
  on semester_weeks (workspace_id, teaching_week)
  where teaching_week is not null;

-- Content is tagged with the teaching week (1-13); exams in the finals
-- period are placed by exams.exam_date instead.
alter table module_contents
  add constraint module_contents_week_number_range
  check (week_number between 1 and 13);

-- Build the standard 17-week calendar for one workspace.
-- Positions: 1-7 = Weeks 1-7, 8 = Recess Week, 9-14 = Weeks 8-13,
-- 15-17 = Finals Weeks 1-3.
create or replace function populate_semester_weeks(
  p_workspace_id uuid,
  p_start_date   date default null
) returns void
language sql as $$
  insert into semester_weeks
    (workspace_id, position, week_type, teaching_week, label, start_date, end_date)
  select
    p_workspace_id,
    pos,
    case
      when pos = 8  then 'recess'::week_type
      when pos > 14 then 'finals'::week_type
      else 'teaching'::week_type
    end,
    case
      when pos < 8              then pos
      when pos between 9 and 14 then pos - 1
    end,
    case
      when pos = 8  then 'Recess Week'
      when pos > 14 then 'Finals Week ' || (pos - 14)
      when pos < 8  then 'Week ' || pos
      else               'Week ' || (pos - 1)
    end,
    p_start_date + (pos - 1) * 7,
    p_start_date + (pos - 1) * 7 + 6
  from generate_series(1, 17) as pos;
$$;

create or replace function workspaces_populate_weeks()
returns trigger
language plpgsql as $$
begin
  perform populate_semester_weeks(new.workspace_id, new.start_date);
  return new;
end;
$$;

create trigger workspaces_after_insert_weeks
  after insert on workspaces
  for each row execute function workspaces_populate_weeks();

-- Filter-friendly view: every content row joined to its calendar week.
create view module_contents_by_week as
select
  mc.*,
  m.workspace_id,
  m.module_code,
  sw.position   as calendar_position,
  sw.label      as week_label,
  sw.week_type,
  sw.start_date as week_start,
  sw.end_date   as week_end
from module_contents mc
join modules m using (module_id)
left join semester_weeks sw
  on sw.workspace_id = m.workspace_id
 and sw.teaching_week = mc.week_number;
