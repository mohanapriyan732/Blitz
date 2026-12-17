-- M3: AI provider usage accounting.
-- One row per provider attempt. Token counts are only stored when the provider
-- actually reported them (never estimated here).

create table public.provider_usage (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references auth.users (id) on delete cascade,
  provider text not null,
  model text not null default '',
  task_class text not null,
  tokens_in integer,
  tokens_out integer,
  latency_ms integer,
  status text not null,
  error_code text,
  created_at timestamptz not null default now(),
  constraint provider_usage_status_check check (
    status in ('succeeded', 'failed', 'rate_limited', 'timeout', 'invalid_response')
  ),
  constraint provider_usage_tokens_check check (
    (tokens_in is null or tokens_in >= 0)
    and (tokens_out is null or tokens_out >= 0)
  ),
  constraint provider_usage_latency_check check (
    latency_ms is null or latency_ms >= 0
  )
);

comment on table public.provider_usage is
  'Per-attempt LLM usage metadata. Never contains prompts or completions.';

create index provider_usage_user_created_idx
  on public.provider_usage (user_id, created_at desc);

create index provider_usage_provider_created_idx
  on public.provider_usage (provider, created_at desc);

alter table public.provider_usage enable row level security;

-- No policies: service-role only. Users see nothing directly in M3.
