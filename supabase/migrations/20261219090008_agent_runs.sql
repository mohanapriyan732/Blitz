-- M13: durable multi-agent orchestration.
-- A run is a bounded, server-controlled agent graph. Each tick performs at most
-- one LLM call, persists a step/checkpoint, and can resume after a crash.
-- Agents never execute tools themselves: proposed calls go through the M4A
-- ToolGateway (permissions, approvals, audit).

create table public.agent_runs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  request text not null,
  status text not null default 'queued',
  graph jsonb not null,
  checkpoint jsonb not null default '{}'::jsonb,
  result jsonb,
  max_calls integer not null default 4,
  calls_used integer not null default 0,
  output_tokens_used integer not null default 0,
  lease_token uuid,
  lease_expires_at timestamptz,
  error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  finished_at timestamptz,
  constraint agent_runs_id_user_unique unique (id, user_id),
  constraint agent_runs_status_check check (
    status in ('queued', 'running', 'waiting_user', 'completed', 'failed', 'cancelled')
  ),
  constraint agent_runs_request_len check (char_length(request) between 3 and 4000),
  constraint agent_runs_graph_array check (jsonb_typeof(graph) = 'array'),
  constraint agent_runs_checkpoint_object check (jsonb_typeof(checkpoint) = 'object'),
  constraint agent_runs_max_calls_check check (max_calls between 1 and 8),
  constraint agent_runs_calls_check check (calls_used >= 0),
  constraint agent_runs_tokens_check check (output_tokens_used >= 0),
  constraint agent_runs_error_len check (error is null or char_length(error) <= 500)
);

create index agent_runs_user_idx on public.agent_runs (user_id, created_at desc);

create index agent_runs_claimable_idx
  on public.agent_runs (created_at)
  where status in ('queued', 'running');

create trigger agent_runs_set_updated_at
  before update on public.agent_runs
  for each row execute function public.set_updated_at();

alter table public.agent_runs enable row level security;

create policy agent_runs_select_own
  on public.agent_runs for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.agent_runs from anon, authenticated;

create table public.agent_steps (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  sequence integer not null,
  role text not null,
  status text not null default 'succeeded',
  output jsonb,
  tool_results jsonb not null default '[]'::jsonb,
  output_tokens integer not null default 0,
  latency_ms integer,
  error text,
  created_at timestamptz not null default now(),
  constraint agent_steps_run_fk
    foreign key (run_id, user_id) references public.agent_runs (id, user_id)
    on delete cascade,
  constraint agent_steps_run_sequence_unique unique (run_id, sequence),
  constraint agent_steps_role_check check (
    role in ('planning', 'research', 'analysis', 'verification')
  ),
  constraint agent_steps_status_check check (status in ('succeeded', 'failed', 'rejected')),
  constraint agent_steps_tokens_check check (output_tokens >= 0),
  constraint agent_steps_error_len check (error is null or char_length(error) <= 500)
);

create index agent_steps_run_idx on public.agent_steps (run_id, sequence);

alter table public.agent_steps enable row level security;

create policy agent_steps_select_own
  on public.agent_steps for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.agent_steps from anon, authenticated;
