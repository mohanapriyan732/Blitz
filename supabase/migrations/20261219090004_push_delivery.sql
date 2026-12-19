-- M9: FCM push delivery, durable outbox and notification preferences.
-- PostgreSQL remains the source of truth; FCM is only a delivery mechanism.
-- No notification content is stored in the outbox: payloads are opaque ids.

-- ---------------------------------------------------------------------------
-- Per-device delivery outbox
-- ---------------------------------------------------------------------------
create table public.notification_deliveries (
  id uuid primary key default gen_random_uuid(),
  notification_id uuid not null
    references public.notifications (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  device_id uuid not null,
  status text not null default 'queued',
  attempts integer not null default 0,
  next_attempt_at timestamptz not null default now(),
  lease_expires_at timestamptz,
  last_error text,
  sent_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint notification_deliveries_device_fk
    foreign key (device_id, user_id)
    references public.devices (id, user_id) on delete cascade,
  -- One delivery per notification and device: scheduling is idempotent.
  constraint notification_deliveries_unique unique (notification_id, device_id),
  constraint notification_deliveries_status_check check (
    status in ('queued', 'sending', 'sent', 'retrying', 'failed', 'skipped')
  ),
  constraint notification_deliveries_attempts_check check (attempts >= 0),
  constraint notification_deliveries_error_len check (
    last_error is null or char_length(last_error) <= 500
  )
);

comment on table public.notification_deliveries is
  'Durable FCM outbox. sent only means FCM accepted the message, never that the user saw it.';

create index notification_deliveries_due_idx
  on public.notification_deliveries (next_attempt_at)
  where status in ('queued', 'retrying');

create index notification_deliveries_user_idx
  on public.notification_deliveries (user_id, created_at desc);

create trigger notification_deliveries_set_updated_at
  before update on public.notification_deliveries
  for each row execute function public.set_updated_at();

alter table public.notification_deliveries enable row level security;

-- Service-only: clients read notifications through /v1/notifications.
revoke all on table public.notification_deliveries from anon, authenticated;

-- ---------------------------------------------------------------------------
-- User notification preferences (server-side, consistent across devices)
-- ---------------------------------------------------------------------------
create table public.notification_preferences (
  user_id uuid primary key references auth.users (id) on delete cascade,
  push_enabled boolean not null default true,
  workflow_completed boolean not null default true,
  workflow_failed boolean not null default true,
  approval_required boolean not null default true,
  automation boolean not null default true,
  system_alert boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create trigger notification_preferences_set_updated_at
  before update on public.notification_preferences
  for each row execute function public.set_updated_at();

alter table public.notification_preferences enable row level security;

create policy notification_preferences_select_own
  on public.notification_preferences for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.notification_preferences
  from anon, authenticated;

-- ---------------------------------------------------------------------------
-- One more notification category: device/integration problems
-- ---------------------------------------------------------------------------
alter table public.notifications drop constraint notifications_type_check;
alter table public.notifications add constraint notifications_type_check check (
  type in (
    'approval_required', 'workflow_completed', 'workflow_failed',
    'automation_executed', 'automation_skipped', 'automation_failed',
    'system_alert'
  )
);
