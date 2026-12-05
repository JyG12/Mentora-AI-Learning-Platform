-- Link public.users to Supabase Auth and store the registration profile.
--
-- Context: the frontend (Login Page.html) now signs users up and in with
-- Supabase Auth directly, passing the registration form fields as user
-- metadata (raw_user_meta_data). Before this migration, public.users was a
-- standalone table with its own generated id, so an auth sign-up created no
-- app user and nothing could own a workspace.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20260909000000_link_users_to_auth.sql
--
-- After applying, repositories.create_user() is obsolete (rows are created
-- by the trigger below) and models.User gains the new profile columns.

-- 1. users.user_id IS the Supabase Auth user id. Only the primary key of
--    auth.users is referenced, as Supabase recommends; deleting the auth
--    user cascades through users -> workspaces -> modules -> contents.
alter table users alter column user_id drop default;

alter table users
  add constraint users_user_id_fkey
  foreign key (user_id) references auth.users (id) on delete cascade;

-- 2. Profile fields collected by the registration form.
alter table users
  add column full_name          text,
  add column school             text,
  add column year_of_study      int  check (year_of_study between 1 and 6),
  add column first_module       text,
  add column daily_goal_minutes int  check (daily_goal_minutes > 0),
  add column reminder_time      time;

-- 3. Create the public.users row whenever an auth user is created.
--    Metadata keys match what Login Page.html sends to supabase.auth.signUp:
--      full_name, school, year_of_study, first_module,
--      daily_goal_minutes, reminder_time
--    Numeric/time values are parsed defensively: a malformed value becomes
--    NULL instead of failing the trigger, because a failing trigger would
--    block every sign-up.
create or replace function public.handle_new_auth_user()
returns trigger
language plpgsql
security definer set search_path = ''
as $$
declare
  meta jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
begin
  insert into public.users (
    user_id, user_email, full_name, school, year_of_study,
    first_module, daily_goal_minutes, reminder_time
  )
  values (
    new.id,
    new.email,
    nullif(meta ->> 'full_name', ''),
    nullif(meta ->> 'school', ''),
    case when meta ->> 'year_of_study' ~ '^[1-6]$'
         then (meta ->> 'year_of_study')::int end,
    nullif(meta ->> 'first_module', ''),
    case when meta ->> 'daily_goal_minutes' ~ '^[0-9]+$'
         then (meta ->> 'daily_goal_minutes')::int end,
    case when meta ->> 'reminder_time' ~ '^[0-2][0-9]:[0-5][0-9]$'
         then (meta ->> 'reminder_time')::time end
  )
  on conflict (user_id) do nothing;
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_auth_user();

-- 4. Row Level Security. RLS is already enabled on every table but no
--    policies exist, so the publishable key currently cannot read or write
--    any row. Let a signed-in user see and edit their own profile.
--    Policies for workspaces/modules/contents are still needed if the browser
--    queries them with the publishable key; alternatively the Flask backend
--    can use SUPABASE_SECRET_KEY server-side (bypasses RLS) and enforce
--    ownership itself after verifying the user's JWT.
create policy "users: read own row"
  on users for select to authenticated
  using ((select auth.uid()) = user_id);

create policy "users: update own row"
  on users for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);
