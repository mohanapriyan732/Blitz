-- M4C: notifications, device commands, dispatch replay protection and
-- notification event de-duplication.

create table public.notifications (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  type text not null,
  title text not null,
  body text not null default '',
  workflow_id uuid references public.workflows (id) on delete set null,
  workflow_execution_id uuid references public.workflow_executions (id) on delete set null,
  automation_id uuid references public.automations (id) on delete set null,
  approval_id uuid references public.approval_requests (id) on delete set null,
  read_at timestamptz,
  created_at timestamptz not null default now(),
  constraint notifications_type_check check (
    type in (
      'approval_required', 'workflow_completed', 'workflow_failed',
      'automation_executed', 'automation_skipped', 'automation_failed'
    )
  ),
  constraint notifications_title_len check (char_length(title) between 1 and 200),
  constraint notifications_body_len check (char_length(body) <= 2000)
);

comment on table public.notifications is
  'Durable in-app notifications. No push delivery is claimed by M4C.';

create index notifications_user_created_idx
  on public.notifications (user_id, created_at desc);

create index notifications_unread_idx
  on public.notifications (user_id)
  where read_at is null;

alter table public.notifications enable row level security;

create policy notifications_select_own
  on public.notifications for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.notifications from anon, authenticated;

-- One notification per (user, event key); also used for workflow event dedupe.
create table public.notification_events (
  event_key text not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  notification_id uuid references public.notifications (id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (event_key, user_id)
);

alter table public.notification_events enable row level security;

revoke all on table public.notification_events from anon, authenticated;

-- ---------------------------------------------------------------------------
-- Device commands (cloud-side contract; Android arrives in M5)
-- ---------------------------------------------------------------------------
create table public.device_commands (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  device_id uuid not null,
  workflow_execution_id uuid references public.workflow_executions (id) on delete set null,
  tool_id text not null,
  tool_version text not null default '1.0.0',
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'pending',
  idempotency_key text not null,
  expires_at timestamptz not null,
  delivered_at timestamptz,
  acked_at timestamptz,
  result jsonb,
  error_category text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint device_commands_device_fk
    foreign key (device_id, user_id)
    references public.devices (id, user_id) on delete cascade,
  constraint device_commands_idempotency_unique
    unique (user_id, idempotency_key),
  constraint device_commands_status_check check (
    status in ('pending', 'claimed', 'acked', 'failed', 'expired', 'cancelled')
  ),
  constraint device_commands_tool_id_check check (
    tool_id ~ '^device\.[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)?$'
  ),
  constraint device_commands_payload_object check (jsonb_typeof(payload) = 'object'),
  constraint device_commands_key_len check (
    char_length(idempotency_key) between 1 and 200
  ),
  constraint device_commands_terminal_check check (
    (status in ('acked', 'failed') and acked_at is not null)
    or (status not in ('acked', 'failed') and acked_at is null)
  )
);

comment on table public.device_commands is
  'Device actions are never confirmed by creation/delivery; only an authenticated device ack.';

create index device_commands_poll_idx
  on public.device_commands (user_id, device_id, status)
  where status in ('pending', 'claimed');

create index device_commands_expiry_idx
  on public.device_commands (expires_at)
  where status in ('pending', 'claimed');

create trigger device_commands_set_updated_at
  before update on public.device_commands
  for each row execute function public.set_updated_at();

alter table public.device_commands enable row level security;

create policy device_commands_select_own
  on public.device_commands for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.device_commands from anon, authenticated;

-- ---------------------------------------------------------------------------
-- HMAC replay protection for internal dispatch requests
-- ---------------------------------------------------------------------------
create table public.dispatch_replays (
  nonce text primary key,
  expires_at timestamptz not null,
  created_at timestamptz not null default now()
);

comment on table public.dispatch_replays is
  'Durable nonce registry. Duplicate dispatch requests are rejected by primary key.';

create index dispatch_replays_expiry_idx on public.dispatch_replays (expires_at);

alter table public.dispatch_replays enable row level security;

revoke all on table public.dispatch_replays from anon, authenticated;

create or replace function public.cleanup_dispatch_replays()
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare
  deleted_count integer;
begin
  delete from public.dispatch_replays where expires_at < now();
  get diagnostics deleted_count = row_count;
  return deleted_count;
end;
$$;

revoke execute on function public.cleanup_dispatch_replays()
  from public, anon, authenticated;
