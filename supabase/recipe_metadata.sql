-- Optional schema upgrade for persisting recipe cook/total times and source type natively.
-- Run in the Supabase SQL Editor if upgrading an existing project.
alter table public.recipes
  add column if not exists cook_time_minutes int,
  add column if not exists total_time_minutes int,
  add column if not exists source_type text;
