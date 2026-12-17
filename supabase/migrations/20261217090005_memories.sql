-- 0005: memories - durable user context.
-- The embedding column and its HNSW index are staged for M3, when the Memory
-- agent activates semantic retrieval (keeps M1 free of a pgvector dependency).

create table public.memories (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  kind text not null,
  content text not null,
  importance smallint not null default 3,
  confidence numeric(3, 2),
  source text not null,
  source_message_id uuid,
  metadata jsonb not null default '{}'::jsonb,
  last_accessed_at timestamptz,
  deleted_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint memories_kind_check check (
    kind in ('preference', 'fact', 'episodic', 'instruction')
  ),
  constraint memories_source_check check (
    source in ('conversation', 'manual', 'tool', 'import')
  ),
  constraint memories_importance_check check (importance between 1 and 5),
  constraint memories_confidence_check check (
    confidence is null or (confidence >= 0 and confidence <= 1)
  ),
  constraint memories_content_len check (char_length(content) between 1 and 4000),
  constraint memories_metadata_object check (jsonb_typeof(metadata) = 'object'),
  -- Provenance message must belong to the same user.
  constraint memories_source_message_owner_fk
    foreign key (source_message_id, user_id)
    references public.messages (id, user_id)
    on delete set null (source_message_id)
);

comment on table public.memories is
  'User memories. Soft delete via deleted_at; hard purge after retention.';
comment on column public.memories.deleted_at is
  'Set on user deletion request; excluded from all retrieval immediately.';

create index memories_user_active_idx
  on public.memories (user_id)
  where deleted_at is null;

create trigger memories_set_updated_at
  before update on public.memories
  for each row execute function public.set_updated_at();

alter table public.memories enable row level security;

create policy memories_select_own
  on public.memories for select
  to authenticated
  using (public.is_owner(user_id) and deleted_at is null);

-- No client write policies: memory writes/deletes go through FastAPI (T1/T2),
-- which enforces ownership, policy and audit.
