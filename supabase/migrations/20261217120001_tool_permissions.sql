-- M4A: per-user tool permissions.
-- Tool definitions live in code; this table stores only user decisions.
-- No permission row means DENY (there is no permissive default).

create table public.tool_permissions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  tool_id text not null,
  decision text not null,
  constraints jsonb not null default '{}'::jsonb,
  expires_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint tool_permissions_user_tool_key unique (user_id, tool_id),
  constraint tool_permissions_decision_check check (
    decision in ('allowed', 'approval_required', 'denied')
  ),
  constraint tool_permissions_tool_id_check check (
    tool_id ~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$'
  ),
  constraint tool_permissions_constraints_object check (jsonb_typeof(constraints) = 'object')
);

comment on table public.tool_permissions is
  'Explicit per-user tool grants. Missing or revoked rows deny execution.';

create index tool_permissions_user_idx on public.tool_permissions (user_id);

create trigger tool_permissions_set_updated_at
  before update on public.tool_permissions
  for each row execute function public.set_updated_at();

alter table public.tool_permissions enable row level security;

create policy tool_permissions_select_own
  on public.tool_permissions for select
  to authenticated
  using (public.is_owner(user_id));

-- Writes are service-role only (validated by the API).
revoke insert, update, delete on table public.tool_permissions from anon, authenticated;
