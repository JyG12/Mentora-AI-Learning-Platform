-- Protege resurfacing: the AI student brings back a weak earlier topic.
--
-- Once the student has taught this week's topic well, the AI student asks
-- about a topic from an earlier week they are weak on (routes/protege.py).
-- That part of the conversation is marked against the earlier topic and
-- saved as its own completed teach-back, so it counts towards that week's
-- mastery (topic_mastery reads completed protege_sessions) without touching
-- the score of the topic the session was started for.
--
--   resurface        on the session being taught: which earlier topic was
--                    brought back and how that part is going, null if none
--   resurfaced_from  on the saved teach-back for the earlier topic: the
--                    session it was brought up in
--
-- Saved teach-backs are written already complete, so the one-active-session
-- index is never in the way.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261011000300_protege_resurface.sql
-- Safe to re-run.

begin;

alter table protege_sessions
  add column if not exists resurface jsonb,
  add column if not exists resurfaced_from uuid references protege_sessions (session_id) on delete set null;

create index if not exists protege_sessions_resurfaced_from_idx
  on protege_sessions (resurfaced_from) where resurfaced_from is not null;

commit;
