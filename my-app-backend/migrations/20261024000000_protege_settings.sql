-- Mentora AI chat settings, one row per student per module (MENTORA_SETTINGS.md).
--
-- protege_settings.settings : {agents, creativity, turns_per_topic, classmates}
--                             as saved by PATCH /api/protege/settings. A
--                             missing row, or a missing key, means the
--                             defaults (routes/protege.py DEFAULT_SETTINGS).
--                             Only the backend service role touches it.
--
-- Until this is applied the chat keeps working with the defaults; only the
-- settings endpoints fail (502).
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261024000000_protege_settings.sql
-- or paste it into the Supabase SQL Editor. Safe to re-run.

begin;

create table if not exists public.protege_settings (
  user_id    text not null references public.users (user_id) on delete cascade,
  module_id  uuid not null references public.modules (module_id) on delete cascade,
  settings   jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now(),
  primary key (user_id, module_id)
);

alter table public.protege_settings enable row level security;
revoke all on public.protege_settings from anon, authenticated;
grant select, insert, update, delete on public.protege_settings to service_role;

commit;
