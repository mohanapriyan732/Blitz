-- M4B: durable workflow definitions, executions, step attempts and approvals.
-- All execution state lives in PostgreSQL; no in-memory queue is authoritative.

-- ---------------------------------------------------------------------------
-- Workflow definitions
-- ---------------------------------------------------------------------------
create table public.workflows (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null,
  description text not null default '',
  status text not null default 'draft',
  plan jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint workflows_status_check check (
    status in ('draft', 'pending_approval', 'ready', 'running', 'paused',
               'completed', 'failed', 'cancelled')
  ),
  constraint workflows_title_len check (char_length(title) between 1 and 200),
  constraint workflows_plan_object check (jsonb_typeof(plan) = 'object'),
  constraint workflows_id_user_key unique (id, user_id)
);

comment on table public.workflows is
  'Validated workflow plans. Execution state lives in workflow_executions.';

create index workflows_user_created_idx on public.workflows (user_id, created_at desc);

create trigger workflows_set_updated_at
  before update on public.workflows
  for each row execute function public.set_updated_at();

alter table public.workflows enable row level security;

create policy workflows_select_own
  on public.workflows for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.workflows from anon, authenticated;

-- ---------------------------------------------------------------------------
-- Workflow steps (validated tool calls; arguments are user-scoped, never audited)
-- ---------------------------------------------------------------------------
create table public.workflow_steps (
  id uuid primary key default gen_random_uuid(),
  workflow_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  sequence_number integer not null,
  tool_id text not null,
  tool_version text not null,
  arguments jsonb not null default '{}'::jsonb,
  argument_hash text not null,
  depends_on integer[] not null default '{}',
  requires_approval boolean not null default false,
  status text not null default 'pending',
  attempt_count integer not null default 0,
  max_attempts integer not null default 3,
  next_retry_at timestamptz,
  last_error_category text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint workflow_steps_workflow_fk
    foreign key (workflow_id, user_id)
    references public.workflows (id, user_id) on delete cascade,
  constraint workflow_steps_sequence_unique unique (workflow_id, sequence_number),
  constraint workflow_steps_id_user_key unique (id, user_id),
  constraint workflow_steps_status_check check (
    status in ('pending', 'ready', 'running', 'waiting_approval',
               'completed', 'failed', 'retry_wait', 'cancelled')
  ),
  constraint workflow_steps_sequence_check check (sequence_number between 1 and 8),
  constraint workflow_steps_attempt_check check (
    attempt_count >= 0 and max_attempts between 1 and 10
  ),
  constraint workflow_steps_hash_check check (argument_hash ~ '^[0-9a-f]{64}$'),
  constraint workflow_steps_tool_id_check check (
    tool_id ~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$'
  ),
  constraint workflow_steps_arguments_object check (jsonb_typeof(arguments) = 'object')
);

comment on table public.workflow_steps is
  'Validated plan steps. Arguments are required for durable re-execution; they are never written to audit logs.';

create index workflow_steps_workflow_idx
  on public.workflow_steps (workflow_id, sequence_number);

create index workflow_steps_claim_idx
  on public.workflow_steps (status, next_retry_at)
  where status in ('ready', 'retry_wait');

create trigger workflow_steps_set_updated_at
  before update on public.workflow_steps
  for each row execute function public.set_updated_at();

alter table public.workflow_steps enable row level security;

create policy workflow_steps_select_own
  on public.workflow_steps for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.workflow_steps from anon, authenticated;

-- ---------------------------------------------------------------------------
-- Workflow executions (one active run per workflow, leased per step)
-- ---------------------------------------------------------------------------
create table public.workflow_executions (
  id uuid primary key default gen_random_uuid(),
  workflow_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  status text not null default 'pending',
  current_step_sequence integer,
  checkpoint jsonb not null default '{}'::jsonb,
  failure jsonb,
  retry_count integer not null default 0,
  lease_owner text,
  lease_token uuid,
  lease_expires_at timestamptz,
  claimed_at timestamptz,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint workflow_executions_workflow_fk
    foreign key (workflow_id, user_id)
    references public.workflows (id, user_id) on delete cascade,
  constraint workflow_executions_status_check check (
    status in ('pending', 'running', 'waiting_approval', 'paused',
               'completed', 'failed', 'cancelled')
  ),
  constraint workflow_executions_lease_check check (
    (lease_owner is null and lease_token is null and lease_expires_at is null)
    or (lease_owner is not null and lease_token is not null and lease_expires_at is not null)
  ),
  constraint workflow_executions_checkpoint_object check (jsonb_typeof(checkpoint) = 'object'),
  constraint workflow_executions_retry_check check (retry_count >= 0)
);

comment on table public.workflow_executions is
  'Durable run state with a fenced lease. One active execution per workflow.';

create unique index workflow_executions_active_unique
  on public.workflow_executions (workflow_id)
  where status in ('pending', 'running', 'waiting_approval', 'paused');

create index workflow_executions_claim_idx
  on public.workflow_executions (lease_expires_at)
  where status in ('pending', 'running');

create index workflow_executions_user_created_idx
  on public.workflow_executions (user_id, created_at desc);

create trigger workflow_executions_set_updated_at
  before update on public.workflow_executions
  for each row execute function public.set_updated_at();

alter table public.workflow_executions enable row level security;

create policy workflow_executions_select_own
  on public.workflow_executions for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.workflow_executions
  from anon, authenticated;

-- ---------------------------------------------------------------------------
-- Step attempts (lease record per execution attempt)
-- ---------------------------------------------------------------------------
create table public.step_executions (
  id uuid primary key default gen_random_uuid(),
  workflow_execution_id uuid not null
    references public.workflow_executions (id) on delete cascade,
  workflow_step_id uuid not null
    references public.workflow_steps (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  attempt_number integer not null,
  idempotency_key text not null,
  status text not null default 'running',
  lease_owner text,
  lease_token uuid,
  lease_expires_at timestamptz,
  claimed_at timestamptz not null default now(),
  tool_execution_id uuid
    references public.tool_execution_records (id) on delete set null,
  error_category text,
  result_metadata jsonb,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  constraint step_executions_attempt_unique unique (workflow_step_id, attempt_number),
  constraint step_executions_idem_unique unique (user_id, idempotency_key),
  constraint step_executions_status_check check (
    status in ('running', 'completed', 'failed', 'cancelled')
  ),
  constraint step_executions_attempt_check check (attempt_number between 1 and 10),
  constraint step_executions_key_len check (char_length(idempotency_key) between 1 and 100),
  constraint step_executions_finished_check check (
    (status = 'running' and finished_at is null)
    or (status <> 'running' and finished_at is not null)
  )
);

comment on table public.step_executions is
  'One row per workflow step attempt: fencing token, lease, tool execution link.';

create index step_executions_execution_idx
  on public.step_executions (workflow_execution_id);

create index step_executions_running_lease_idx
  on public.step_executions (lease_expires_at)
  where status = 'running';

alter table public.step_executions enable row level security;

create policy step_executions_select_own
  on public.step_executions for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.step_executions
  from anon, authenticated;

-- ---------------------------------------------------------------------------
-- Approval requests
-- ---------------------------------------------------------------------------
create table public.approval_requests (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  workflow_id uuid not null,
  workflow_execution_id uuid not null
    references public.workflow_executions (id) on delete cascade,
  workflow_step_id uuid not null
    references public.workflow_steps (id) on delete cascade,
  step_execution_id uuid
    references public.step_executions (id) on delete set null,
  tool_id text not null,
  tool_version text not null,
  argument_hash text not null,
  action_summary text not null,
  status text not null default 'pending',
  expires_at timestamptz not null,
  decided_by uuid references auth.users (id) on delete set null,
  decided_at timestamptz,
  consumed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint approval_requests_workflow_fk
    foreign key (workflow_id, user_id)
    references public.workflows (id, user_id) on delete cascade,
  constraint approval_requests_status_check check (
    status in ('pending', 'approved', 'denied', 'expired', 'consumed', 'cancelled')
  ),
  constraint approval_requests_hash_check check (argument_hash ~ '^[0-9a-f]{64}$'),
  constraint approval_requests_summary_len check (
    char_length(action_summary) between 1 and 1000
  )
);

comment on table public.approval_requests is
  'Human approval bound to one exact action (tool, version, canonical argument hash).';

-- At most one open request per step; decisions are single-use.
create unique index approval_requests_pending_step_unique
  on public.approval_requests (workflow_step_id)
  where status = 'pending';

create index approval_requests_user_status_idx
  on public.approval_requests (user_id, status, created_at desc);

create trigger approval_requests_set_updated_at
  before update on public.approval_requests
  for each row execute function public.set_updated_at();

alter table public.approval_requests enable row level security;

create policy approval_requests_select_own
  on public.approval_requests for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.approval_requests
  from anon, authenticated;
