-- M16: durable, multi-instance rate limiting.
-- The in-memory limiter remains the default for local development; this table
-- makes limits correct across API instances when RATE_LIMIT_BACKEND=postgres.

create table public.rate_limit_windows (
  key text not null,
  window_start timestamptz not null,
  count integer not null default 0,
  primary key (key, window_start),
  constraint rate_limit_windows_count_check check (count >= 0),
  constraint rate_limit_windows_key_len check (char_length(key) <= 200)
);

create index rate_limit_windows_start_idx on public.rate_limit_windows (window_start);

alter table public.rate_limit_windows enable row level security;

-- Service-only: no client reads or writes.
revoke all on table public.rate_limit_windows from anon, authenticated;
