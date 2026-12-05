-- How accurately learning outcomes are extracted from course outlines.
--
-- Students already judge every extracted outcome: they keep it, reword it,
-- drop it, or add one the AI missed. outcome_accuracy.py turns that into
-- precision (how much of what the AI found was right) and recall (how much of
-- the real list it found), per outline and per prompt version. Two things
-- were missing to do that:
--
--   ai_text         what the AI wrote, so a reworded outcome can be told
--                   apart from one kept as it was
--   prompt_version  which version of the extraction prompt (and model)
--                   wrote it, so a prompt change can be compared before/after
--
-- Outcomes extracted before this migration get their current text as ai_text:
-- any rewording done before now cannot be recovered and counts as kept.
--
-- Apply with (from the backend directory):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261011000400_outcome_accuracy.sql
-- Safe to re-run.

begin;

alter table learning_outcomes
  add column if not exists ai_text text,
  add column if not exists prompt_version text;

update learning_outcomes
   set ai_text = outcome_text
 where source = 'ai' and ai_text is null;

commit;
