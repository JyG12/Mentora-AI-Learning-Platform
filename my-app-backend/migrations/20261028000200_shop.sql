-- The mascot shop: coins from finished focus blocks, spent on things for the
-- mascot to wear (shop.py has the catalogue and the prices).
--
-- shop_purchases  one row per item a student has bought; each item is bought
--                 once. price is what was paid, so a later price change does
--                 not alter anyone's balance (coins earned less prices paid).
-- users.mascot_gear  what the mascot is wearing, {slot: item_id}, e.g.
--                 {"hat": "cap", "background": "night"}; empty is nothing.
--
-- Apply with (from the backend directory), or paste into the Supabase SQL Editor:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/20261028000200_shop.sql
-- Safe to re-run. To take it out again:
--   drop table if exists shop_purchases; alter table users drop column if exists mascot_gear;

begin;

alter table users add column if not exists mascot_gear jsonb not null default '{}'::jsonb;

create table if not exists shop_purchases (
  user_id      text not null references users (user_id) on delete cascade on update cascade,
  item_id      text not null check (char_length(item_id) between 1 and 40),
  price        integer not null check (price >= 0),
  purchased_at timestamptz not null default now(),
  primary key (user_id, item_id)
);

-- Only the backend (the service role) reads this, like every other table.
alter table shop_purchases enable row level security;

commit;
