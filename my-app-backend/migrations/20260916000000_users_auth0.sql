-- Move public.users from Supabase Auth ids to Auth0 ids.
--
-- Context: authentication moved from Supabase Auth to Auth0. The Flask
-- backend now creates the Auth0 user and the public.users row itself
-- (auth.py /api/register) using the Supabase secret key, so the
-- auth.users trigger, the FK to auth.users and the auth.uid() policies from
-- 20260909000000_link_users_to_auth.sql no longer apply. Auth0 user ids are
-- strings like "auth0|68c8f1a2b3c4d5e6f7a8b9c0", not uuids.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260916000000_users_auth0.sql
--
-- Safe to run whether or not 20260909000000 was applied.

begin;

-- 1. Nothing is created from auth.users any more.
drop trigger if exists on_auth_user_created on auth.users;
drop function if exists public.handle_new_auth_user();

-- 2. auth.uid() is always null for Auth0 callers, so these policies could
--    never match, and Postgres refuses to retype a column a policy uses.
--    The backend reads and writes users with the secret key instead.
drop policy if exists "users: read own row" on users;
drop policy if exists "users: update own row" on users;

-- 3. user_id becomes the Auth0 subject (text). The FK from workspaces has to
--    come off while the key column changes type; existing uuid values are
--    kept as their text form.
alter table users drop constraint if exists users_user_id_fkey;
alter table workspaces drop constraint if exists workspaces_user_id_fkey;

alter table users alter column user_id drop default;
alter table users alter column user_id type text using user_id::text;
alter table workspaces alter column user_id type text using user_id::text;

-- on update cascade: /api/register re-links a Supabase-era row (same email)
-- to its new Auth0 id, and the user's workspaces must follow.
alter table workspaces
  add constraint workspaces_user_id_fkey
  foreign key (user_id) references users (user_id)
  on delete cascade on update cascade;

-- 4. Profile fields collected by the registration form (no-op when
--    20260909000000 already added them).
alter table users
  add column if not exists full_name          text,
  add column if not exists school             text,
  add column if not exists year_of_study      int  check (year_of_study between 1 and 6),
  add column if not exists first_module       text,
  add column if not exists daily_goal_minutes int  check (daily_goal_minutes > 0),
  add column if not exists reminder_time      time;

commit;
