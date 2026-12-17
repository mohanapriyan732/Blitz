-- 0004: conversations and messages.

create table public.conversations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null default '',
  last_message_at timestamptz,
  archived_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  -- Composite key so child tables can enforce same-owner relationships.
  constraint conversations_id_user_id_key unique (id, user_id),
  constraint conversations_title_len check (char_length(title) <= 500)
);

comment on table public.conversations is
  'Chat threads. Ownership is (id, user_id); messages reference both.';

create index conversations_user_last_message_idx
  on public.conversations (user_id, last_message_at desc nulls last);

create trigger conversations_set_updated_at
  before update on public.conversations
  for each row execute function public.set_updated_at();

alter table public.conversations enable row level security;

create policy conversations_select_own
  on public.conversations for select
  to authenticated
  using (public.is_owner(user_id));

-- No client write policies: FastAPI owns conversation mutations.


create table public.messages (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  role text not null,
  content text not null,
  content_json jsonb,
  client_message_id text,
  provider text,
  model text,
  token_count integer,
  created_at timestamptz not null default now(),
  constraint messages_role_check check (role in ('user', 'assistant', 'system', 'tool')),
  constraint messages_content_len check (char_length(content) <= 100000),
  constraint messages_token_count_check check (token_count is null or token_count >= 0),
  constraint messages_client_message_id_len check (
    client_message_id is null or char_length(client_message_id) between 1 and 100
  ),
  constraint messages_id_user_id_key unique (id, user_id),
  -- A message's owner must be the conversation's owner.
  constraint messages_conversation_owner_fk
    foreign key (conversation_id, user_id)
    references public.conversations (id, user_id)
    on delete cascade
);

comment on table public.messages is
  'Immutable conversation messages. No updated_at by design.';

create index messages_conversation_created_idx
  on public.messages (conversation_id, created_at);

-- Retry-safe client sends: the same client id cannot create two messages.
create unique index messages_client_message_key
  on public.messages (conversation_id, client_message_id)
  where client_message_id is not null;

alter table public.messages enable row level security;

create policy messages_select_own
  on public.messages for select
  to authenticated
  using (public.is_owner(user_id));

-- No client write policies: FastAPI persists user and assistant messages.
