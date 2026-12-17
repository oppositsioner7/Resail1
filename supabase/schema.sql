-- Lurk accounts: one row per user with their saved items, history, sizes
-- and settings. Run this once in Supabase: SQL Editor -> New query -> Run.

create table if not exists public.profiles (
  user_id    uuid primary key references auth.users (id) on delete cascade,
  data       jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now(),
  constraint profiles_data_size check (pg_column_size(data) < 1000000)
);

alter table public.profiles enable row level security;

-- Each person can see and change only their own row.
drop policy if exists "read own profile" on public.profiles;
drop policy if exists "add own profile" on public.profiles;
drop policy if exists "change own profile" on public.profiles;
drop policy if exists "delete own profile" on public.profiles;
create policy "read own profile" on public.profiles
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "add own profile" on public.profiles
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "change own profile" on public.profiles
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "delete own profile" on public.profiles
  for delete to authenticated using ((select auth.uid()) = user_id);

grant select, insert, update, delete on public.profiles to authenticated;
revoke all on public.profiles from anon;

-- "Удалить аккаунт" in the app: removes the signed-in user and, through the
-- foreign key, their profile row.
create or replace function public.delete_me()
returns void
language sql
security definer
set search_path = ''
as $$
  delete from auth.users where id = auth.uid();
$$;
revoke execute on function public.delete_me() from public, anon;
grant execute on function public.delete_me() to authenticated;
