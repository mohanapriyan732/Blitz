-- M4C: durable automations and scheduled occurrences.
-- Automations describe *when* a workflow should run; each due instant becomes
-- exactly one scheduled_occurrence, which creates at most one workflow run.

-- Composite ownership key needed by device_commands (created in the next migration).
alter table public.devices add constraint devices_id_user_key unique (id, user_id);

create table public.automations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  workflow_id uuid not null,
  title text not null,
  description text not null default '',
  kind text not null,
  schedule jsonb not null,
  timezone text not null,
  status text not null default 'active',
  misfire_policy text not null default 'skip',
  max_catch_up integer not null default 3,
  next_run_at timestamptz,
  last_run_at timestamptz,
  ends_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint automations_id_user_key unique (id, user_id),
  constraint automations_workflow_fk
    foreign key (workflow_id, user_id)
    references public.workflows (id, user_id) on delete cascade,
  constraint automations_kind_check check (kind in ('one_time', 'recurring')),
  constraint automations_status_check check (
    status in ('active', 'running', 'paused', 'cancelled', 'expired', 'completed')
  ),
  constraint automations_misfire_check check (
    misfire_policy in ('skip', 'coalesce', 'catch_up')
  ),
  constraint automations_catch_up_check check (max_catch_up between 0 and 10),
  constraint automations_title_len check (char_length(title) between 1 and 200),
  constraint automations_timezone_len check (char_length(timezone) between 1 and 64),
  constraint automations_schedule_object check (jsonb_typeof(schedule) = 'object')
);

comment on table public.automations is
  'Validated schedules bound to a workflow. next_run_at is UTC; timezone preserves local intent.';

create index automations_user_created_idx
  on public.automations (user_id, created_at desc);

create index automations_due_idx
  on public.automations (next_run_at)
  where status = 'active';

create trigger automations_set_updated_at
  before update on public.automations
  for each row execute function public.set_updated_at();

alter table public.automations enable row level security;

create policy automations_select_own
  on public.automations for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.automations from anon, authenticated;


create table public.scheduled_occurrences (
  id uuid primary key default gen_random_uuid(),
  automation_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  occurrence_at timestamptz not null,
  run_at timestamptz not null default now(),
  status text not null default 'pending',
  idempotency_key text not null,
  workflow_execution_id uuid references public.workflow_executions (id) on delete set null,
  lease_owner text,
  lease_expires_at timestamptz,
  error_category text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint scheduled_occurrences_automation_fk
    foreign key (automation_id, user_id)
    references public.automations (id, user_id) on delete cascade,
  constraint scheduled_occurrences_occurrence_unique
    unique (automation_id, occurrence_at),
  constraint scheduled_occurrences_idempotency_unique
    unique (user_id, idempotency_key),
  constraint scheduled_occurrences_status_check check (
    status in ('pending', 'claimed', 'dispatched', 'skipped', 'failed')
  ),
  constraint scheduled_occurrences_key_len check (
    char_length(idempotency_key) between 1 and 200
  ),
  constraint scheduled_occurrences_lease_check check (
    (lease_owner is null and lease_expires_at is null)
    or (lease_owner is not null and lease_expires_at is not null)
  )
);

comment on table public.scheduled_occurrences is
  'One row per intended run. Uniqueness prevents duplicate workflows per occurrence.';

create index scheduled_occurrences_claim_idx
  on public.scheduled_occurrences (run_at)
  where status = 'pending';

create index scheduled_occurrences_user_created_idx
  on public.scheduled_occurrences (user_id, created_at desc);

create trigger scheduled_occurrences_set_updated_at
  before update on public.scheduled_occurrences
  for each row execute function public.set_updated_at();

alter table public.scheduled_occurrences enable row level security;

create policy scheduled_occurrences_select_own
  on public.scheduled_occurrences for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.scheduled_occurrences
  from anon, authenticated;
