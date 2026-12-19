-- M10: Google Calendar and Gmail integration foundation.
-- Tokens are encrypted at rest by the API (AES-256-GCM) instead of Supabase
-- Vault so the same code runs on Supabase and on a plain PostgreSQL dev/test
-- database. Credentials are service-only.

create table public.integrations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  provider text not null,
  external_account_id text,
  external_email text,
  scopes text[] not null default '{}',
  status text not null default 'active',
  metadata jsonb not null default '{}'::jsonb,
  last_synced_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  -- One connected account per provider per user.
  constraint integrations_user_provider_unique unique (user_id, provider),
  -- Enables the composite owner FK from integration_credentials.
  constraint integrations_id_user_unique unique (id, user_id),
  constraint integrations_provider_check check (provider in ('google')),
  constraint integrations_status_check check (status in ('active', 'revoked', 'error')),
  constraint integrations_metadata_object check (jsonb_typeof(metadata) = 'object')
);

create trigger integrations_set_updated_at
  before update on public.integrations
  for each row execute function public.set_updated_at();

alter table public.integrations enable row level security;

create policy integrations_select_own
  on public.integrations for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.integrations from anon, authenticated;

create table public.integration_credentials (
  integration_id uuid primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  access_token_enc bytea not null,
  refresh_token_enc bytea,
  token_expires_at timestamptz,
  scopes text,
  token_type text not null default 'Bearer',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint integration_credentials_owner unique (integration_id, user_id),
  constraint integration_credentials_integration_fk
    foreign key (integration_id, user_id)
    references public.integrations (id, user_id) on delete cascade
);

create trigger integration_credentials_set_updated_at
  before update on public.integration_credentials
  for each row execute function public.set_updated_at();

alter table public.integration_credentials enable row level security;
revoke all on table public.integration_credentials from anon, authenticated;

-- Single-use, hashed OAuth state. The browser callback carries no JWT, so the
-- state row is the only link back to the authenticated user who started it.
create table public.integration_oauth_states (
  state_hash text primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  provider text not null,
  scopes text not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  consumed_at timestamptz
);

create index integration_oauth_states_expiry_idx
  on public.integration_oauth_states (expires_at);

alter table public.integration_oauth_states enable row level security;
revoke all on table public.integration_oauth_states from anon, authenticated;
