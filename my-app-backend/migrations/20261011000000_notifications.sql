-- Apply after the initial schema and users_auth0 migrations.
-- Auth0 identities are verified by Flask; browser roles have no direct access.
begin;

create table public.notifications (
  notification_id uuid primary key default gen_random_uuid(),
  user_id text not null references public.users(user_id) on delete cascade,
  module_id uuid references public.modules(module_id) on delete set null,
  title text not null check (length(trim(title)) between 1 and 200),
  message text not null default '' check (length(message) <= 5000),
  type text not null default 'info' check (length(trim(type)) between 1 and 50),
  read_at timestamptz,
  created_at timestamptz not null default now()
);

create index notifications_user_created_idx
  on public.notifications(user_id, created_at desc, notification_id desc);
create index notifications_user_unread_idx
  on public.notifications(user_id) where read_at is null;

alter table public.notifications enable row level security;
revoke all on public.notifications from anon, authenticated;
grant select, insert, update, delete on public.notifications to service_role;

commit;
