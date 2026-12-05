-- Friends: a name#tag for every student, and friendships between them.
--
-- users.handle + users.handle_tag make the name#tag a friend types to find
-- someone, e.g. jayce#4821. The name part is the student's to change; the
-- four-digit tag is picked at random so two students can both be "jayce".
-- Matching ignores case, so Jayce#4821 and jayce#4821 are one person. Both
-- are null until the student first opens Friends, which is when the backend
-- (routes/friends.py) gives them one.
--
-- friendships holds one row per pair of students, whoever asked first:
--
--   status  pending   requester asked, addressee has not answered
--           accepted  friends: each sees the other's focus time
--
-- Declining, cancelling and unfriending all delete the row, so asking again
-- later starts afresh. The pair index stops a second row for the same two
-- students in either direction.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261028000000_friends.sql
-- Safe to re-run. To take it out again:
--   drop table if exists friendships;
--   alter table users drop column if exists handle, drop column if exists handle_tag;

begin;

alter table users add column if not exists handle text
  check (handle ~ '^[A-Za-z0-9_]{2,20}$');
alter table users add column if not exists handle_tag text
  check (handle_tag ~ '^[0-9]{4}$');

create unique index if not exists users_handle_tag_idx
  on users (lower(handle), handle_tag)
  where handle is not null;

create table if not exists friendships (
  friendship_id uuid primary key default gen_random_uuid(),
  requester_id  text not null references users (user_id) on delete cascade on update cascade,
  addressee_id  text not null references users (user_id) on delete cascade on update cascade,
  status        text not null default 'pending' check (status in ('pending', 'accepted')),
  created_at    timestamptz not null default now(),
  responded_at  timestamptz,
  check (requester_id <> addressee_id)
);

create unique index if not exists friendships_pair_idx
  on friendships (least(requester_id, addressee_id), greatest(requester_id, addressee_id));

create index if not exists friendships_addressee_idx on friendships (addressee_id);

-- Only the backend (the service role) reads these, like every other table.
-- focus_sessions (20261027000000) was created without this; it is added here.
alter table friendships enable row level security;
alter table focus_sessions enable row level security;

commit;
