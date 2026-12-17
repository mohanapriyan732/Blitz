-- 0003: devices - Android (and future) clients registered by a user.

create table public.devices (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  device_name text not null,
  platform text not null default 'android',
  app_version text,
  android_sdk integer,
  fcm_token text,
  fcm_token_updated_at timestamptz,
  timezone text,
  last_seen_at timestamptz,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint devices_platform_check check (platform in ('android', 'web', 'ios')),
  constraint devices_name_len check (char_length(device_name) between 1 and 100),
  constraint devices_android_sdk_check check (
    android_sdk is null or android_sdk between 21 and 100
  ),
  constraint devices_timezone_len check (
    timezone is null or char_length(timezone) between 1 and 64
  )
);

comment on table public.devices is
  'Registered client devices. FCM tokens are delivery metadata, never logged.';

create index devices_user_id_idx on public.devices (user_id);

-- One device per push token; a re-registered token must update the old row.
create unique index devices_fcm_token_key
  on public.devices (fcm_token)
  where fcm_token is not null;

create trigger devices_set_updated_at
  before update on public.devices
  for each row execute function public.set_updated_at();

alter table public.devices enable row level security;

create policy devices_select_own
  on public.devices for select
  to authenticated
  using (public.is_owner(user_id));

-- Registration/deactivation is done by FastAPI; no client write policies.
