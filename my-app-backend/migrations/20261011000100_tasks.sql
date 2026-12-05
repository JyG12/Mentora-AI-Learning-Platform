-- Apply after initial_schema and users_auth0. Personal tasks use Auth0 IDs.
begin;
create table public.tasks (
  task_id uuid primary key default gen_random_uuid(),
  user_id text not null references public.users(user_id) on delete cascade,
  title text not null check (length(trim(title)) between 1 and 500),
  meta text not null default '' check (length(meta) <= 500),
  completed boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index tasks_user_created_idx on public.tasks(user_id, created_at, task_id);
create function public.tasks_touch_updated_at() returns trigger
language plpgsql set search_path = public as $$
begin
  new.updated_at = now();
  return new;
end;
$$;
create trigger tasks_touch_updated_at before update on public.tasks
  for each row execute function public.tasks_touch_updated_at();
alter table public.tasks enable row level security;
revoke all on public.tasks from anon, authenticated;
grant select, insert, update, delete on public.tasks to service_role;
commit;
