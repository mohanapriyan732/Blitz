-- 0002: profiles - 1:1 extension of auth.users.

create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text not null default '',
  timezone text not null default 'UTC',
  locale text not null default 'en',
  preferences jsonb not null default '{}'::jsonb,
  daily_ai_request_limit integer,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint profiles_timezone_len check (char_length(timezone) between 1 and 64),
  constraint profiles_locale_len check (char_length(locale) between 2 and 16),
  constraint profiles_daily_ai_limit check (
    daily_ai_request_limit is null or daily_ai_request_limit > 0
  ),
  constraint profiles_preferences_object check (jsonb_typeof(preferences) = 'object')
);

comment on table public.profiles is
  'Per-user settings. id is the Supabase auth user id; email lives in auth.users.';
comment on column public.profiles.daily_ai_request_limit is
  'Per-user AI request budget override; enforced server-side, not editable by clients.';

create trigger profiles_set_updated_at
  before update on public.profiles
  for each row execute function public.set_updated_at();

alter table public.profiles enable row level security;

-- Clients may read their own profile. Updates go through FastAPI so that
-- quota-related columns (daily_ai_request_limit) cannot be self-modified.
create policy profiles_select_own
  on public.profiles for select
  to authenticated
  using (public.is_owner(id));

-- No INSERT/UPDATE/DELETE policies: insert is done by the auth trigger,
-- writes by the server, deletion cascades from auth.users.

-- Create a profile whenever a Supabase auth user is created.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (id, display_name, timezone, locale)
  values (
    new.id,
    coalesce(
      nullif(new.raw_user_meta_data ->> 'display_name', ''),
      split_part(coalesce(new.email, ''), '@', 1)
    ),
    coalesce(nullif(new.raw_user_meta_data ->> 'timezone', ''), 'UTC'),
    coalesce(nullif(new.raw_user_meta_data ->> 'locale', ''), 'en')
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

comment on function public.handle_new_user() is
  'SECURITY DEFINER trigger that creates a profile row for a new auth user.';

-- Not callable by clients; only the trigger runs it.
revoke execute on function public.handle_new_user() from public, anon, authenticated;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();
