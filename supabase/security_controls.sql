-- Shared usage limits and logout-all stamps.
-- Apply once on the existing database after a backup.
-- The backend uses the service role, which bypasses row level security.
-- These tables are not granted to anon or authenticated clients.

create table if not exists public.api_usage_buckets (
  user_id uuid not null,
  bucket text not null,
  window_start date not null,
  used integer not null default 0,
  primary key (user_id, bucket, window_start)
);

create table if not exists public.auth_session_revocations (
  user_id uuid primary key references auth.users(id) on delete cascade,
  revoked_at bigint not null
);

alter table public.api_usage_buckets enable row level security;
alter table public.auth_session_revocations enable row level security;

revoke all on public.api_usage_buckets from anon, authenticated;
revoke all on public.auth_session_revocations from anon, authenticated;

-- One transaction reserves the user bucket and the application bucket.
-- -1 means the user limit was already reached. -2 means the application limit was.
-- Neither row changes when a limit would be exceeded.
drop function if exists public.reserve_api_usage(uuid, text, date, integer);

create or replace function public.reserve_api_usage(
  p_user_id uuid,
  p_bucket text,
  p_window date,
  p_limit integer,
  p_global_limit integer
) returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  global_user uuid := '00000000-0000-0000-0000-000000000000';
  user_used integer;
  global_used integer;
begin
  perform pg_advisory_xact_lock(hashtextextended(p_user_id::text || '|' || p_bucket || '|' || p_window::text, 0));
  perform pg_advisory_xact_lock(hashtextextended('global|' || p_window::text, 0));

  select used into user_used
    from public.api_usage_buckets
    where user_id = p_user_id and bucket = p_bucket and window_start = p_window
    for update;
  if coalesce(user_used, 0) + 1 > p_limit then
    return -1;
  end if;

  select used into global_used
    from public.api_usage_buckets
    where user_id = global_user and bucket = 'global' and window_start = p_window
    for update;
  if coalesce(global_used, 0) + 1 > p_global_limit then
    return -2;
  end if;

  insert into public.api_usage_buckets (user_id, bucket, window_start, used)
  values (p_user_id, p_bucket, p_window, coalesce(user_used, 0) + 1)
  on conflict (user_id, bucket, window_start)
  do update set used = excluded.used;

  insert into public.api_usage_buckets (user_id, bucket, window_start, used)
  values (global_user, 'global', p_window, coalesce(global_used, 0) + 1)
  on conflict (user_id, bucket, window_start)
  do update set used = excluded.used;

  return coalesce(user_used, 0) + 1;
end;
$$;

revoke all on function public.reserve_api_usage(uuid, text, date, integer, integer) from public, anon, authenticated;
grant execute on function public.reserve_api_usage(uuid, text, date, integer, integer) to service_role;
