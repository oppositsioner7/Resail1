-- Lurk "Распознать точнее" (AI identification): daily limits.
-- Run once in Supabase: SQL Editor -> New query -> paste this file -> Run.
-- Change the two numbers below to raise or lower the limits, then Run again.
--
--   per person per day: 20
--   everyone together per day: 200   (each check costs about 1-3 US cents)

create table if not exists public.ai_usage (
  user_id uuid not null references auth.users (id) on delete cascade,
  day     date not null,
  n       int  not null default 0,
  primary key (user_id, day)
);
alter table public.ai_usage enable row level security;   -- no policies: only ai_take() touches it
revoke all on public.ai_usage from anon, authenticated;

-- Takes one check from the caller's allowance.
-- Returns how many they have left today, or -1 not signed in, -2 personal limit, -3 limit for everyone.
create or replace function public.ai_take()
returns int
language plpgsql
security definer
set search_path = ''
as $$
declare
  per_user constant int := 20;
  per_day  constant int := 200;
  uid   uuid := auth.uid();
  d     date := (now() at time zone 'utc')::date;
  mine  int;
  total int;
begin
  if uid is null then return -1; end if;
  perform pg_advisory_xact_lock(hashtext('lurk-ai-take'));
  select coalesce(sum(n), 0) into total from public.ai_usage where day = d;
  select coalesce(max(n), 0) into mine from public.ai_usage where user_id = uid and day = d;
  if mine >= per_user then return -2; end if;
  if total >= per_day then return -3; end if;
  insert into public.ai_usage (user_id, day, n) values (uid, d, 1)
    on conflict (user_id, day) do update set n = public.ai_usage.n + 1;
  delete from public.ai_usage where day < d - 30;
  return per_user - mine - 1;
end
$$;
revoke execute on function public.ai_take() from public, anon;
grant execute on function public.ai_take() to authenticated;
