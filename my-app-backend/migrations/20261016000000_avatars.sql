-- Profile photos.
--
-- users.avatar_url : the public URL of the student's photo in the avatars
--                    bucket; null is no photo.
-- avatars bucket   : public read, so the URL works in an <img> without a
--                    token. No storage policies are added: only the Flask
--                    backend writes, with SUPABASE_SECRET_KEY
--                    (POST/DELETE /api/me/avatar in auth.py).
--                    {user folder}/{uuid}.{jpg|png|webp}, a new name per
--                    upload so no cache ever serves an old photo.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261016000000_avatars.sql
-- or paste it into the Supabase SQL Editor. Safe to re-run.

begin;

alter table users add column if not exists avatar_url text;

-- file_size_limit is bytes: 2 MB, matching storage.AVATAR_MAX_BYTES.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('avatars', 'avatars', true, 2097152, array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do update
  set public             = excluded.public,
      file_size_limit    = excluded.file_size_limit,
      allowed_mime_types = excluded.allowed_mime_types;

commit;
