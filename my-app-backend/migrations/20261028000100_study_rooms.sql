-- Study rooms: friends focusing together, each on their own timer.
--
-- A room belongs to the student who opened it; only the owner's friends can
-- see it or join (routes/rooms.py checks friendships). Everyone in it sees
-- each member's focus timer from focus_sessions, so a room stores no timer
-- of its own.
--
-- study_room_members has one row per student who is in a room, and a
-- student is in at most one room at a time (user_id is the key). The page
-- touches last_seen_at whenever it polls; someone not seen for a couple of
-- minutes (the tab was shut) is dropped from the room. When the last member
-- leaves, the room is deleted; when the owner leaves, the longest-standing
-- member takes it over.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261028000100_study_rooms.sql
-- Safe to re-run. To take it out again:
--   drop table if exists study_room_members; drop table if exists study_rooms;

begin;

create table if not exists study_rooms (
  room_id    uuid primary key default gen_random_uuid(),
  owner_id   text not null references users (user_id) on delete cascade on update cascade,
  name       text not null check (char_length(name) between 1 and 40),
  created_at timestamptz not null default now()
);

create index if not exists study_rooms_owner_idx on study_rooms (owner_id);

create table if not exists study_room_members (
  user_id      text primary key references users (user_id) on delete cascade on update cascade,
  room_id      uuid not null references study_rooms (room_id) on delete cascade,
  joined_at    timestamptz not null default now(),
  last_seen_at timestamptz not null default now()
);

create index if not exists study_room_members_room_idx on study_room_members (room_id);

-- Only the backend (the service role) reads these, like every other table.
alter table study_rooms enable row level security;
alter table study_room_members enable row level security;

commit;
