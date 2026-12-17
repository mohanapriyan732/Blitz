-- M4A: durable tool execution records and append-only audit logs.

create table public.tool_execution_records (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  request_id uuid not null,
  tool_id text not null,
  tool_version text not null,
  idempotency_key text,
  argument_hash text not null,
  permission_decision text not null,
  approval_required boolean not null default false,
  status text not null,
  error_category text,
  result jsonb,
  result_metadata jsonb,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  duration_ms integer,
  created_at timestamptz not null default now(),
  constraint tool_execution_records_status_check check (
    status in (
      'running', 'succeeded', 'failed', 'timed_out', 'denied',
      'approval_required', 'rate_limited', 'ambiguous'
    )
  ),
  constraint tool_execution_records_permission_check check (
    permission_decision in ('allowed', 'approval_required', 'denied', 'not_granted')
  ),
  constraint tool_execution_records_tool_id_check check (
    tool_id ~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$'
  ),
  constraint tool_execution_records_hash_check check (
    argument_hash ~ '^[0-9a-f]{64}$'
  ),
  constraint tool_execution_records_idempotency_len check (
    idempotency_key is null or char_length(idempotency_key) between 1 and 100
  ),
  constraint tool_execution_records_duration_check check (
    duration_ms is null or duration_ms >= 0
  ),
  constraint tool_execution_records_finished_check check (
    (status = 'running' and finished_at is null)
    or (status <> 'running' and finished_at is not null)
  )
);

comment on table public.tool_execution_records is
  'Durable per-call state. Stores hashed arguments, never raw argument values.';

create unique index tool_execution_records_idempotency_key
  on public.tool_execution_records (user_id, idempotency_key)
  where idempotency_key is not null;

create index tool_execution_records_user_created_idx
  on public.tool_execution_records (user_id, created_at desc);

create index tool_execution_records_user_tool_started_idx
  on public.tool_execution_records (user_id, tool_id, started_at desc);

alter table public.tool_execution_records enable row level security;

-- No client policies and no client privileges: API/service role only.
revoke all on table public.tool_execution_records from anon, authenticated;


create table public.tool_audit_logs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  execution_id uuid references public.tool_execution_records (id) on delete set null,
  request_id uuid not null,
  tool_id text not null,
  tool_version text not null,
  argument_hash text not null,
  permission_decision text not null,
  approval_required boolean not null,
  status text not null,
  error_category text,
  started_at timestamptz not null,
  finished_at timestamptz,
  duration_ms integer,
  result_metadata jsonb,
  created_at timestamptz not null default now(),
  constraint tool_audit_logs_hash_check check (argument_hash ~ '^[0-9a-f]{64}$'),
  constraint tool_audit_logs_duration_check check (duration_ms is null or duration_ms >= 0)
);

comment on table public.tool_audit_logs is
  'Append-only execution audit. Contains no raw arguments and no results.';

create index tool_audit_logs_user_created_idx
  on public.tool_audit_logs (user_id, created_at desc);

create index tool_audit_logs_tool_created_idx
  on public.tool_audit_logs (tool_id, created_at desc);

alter table public.tool_audit_logs enable row level security;

create policy tool_audit_logs_select_own
  on public.tool_audit_logs for select
  to authenticated
  using (public.is_owner(user_id));

-- Append-only enforcement: privileges plus a guard trigger.
revoke all on table public.tool_audit_logs from anon;
revoke insert, update, delete on table public.tool_audit_logs from authenticated;
grant select on table public.tool_audit_logs to authenticated;
revoke update, delete on table public.tool_audit_logs from service_role;

create or replace function public.prevent_audit_mutation()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  raise exception 'tool_audit_logs is append-only';
end;
$$;

create trigger tool_audit_logs_no_mutation
  before update or delete on public.tool_audit_logs
  for each row execute function public.prevent_audit_mutation();
