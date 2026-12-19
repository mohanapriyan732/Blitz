-- M11: persisted planning previews.
-- A draft is the durable state between an LLM proposal, optional clarification
-- answers and explicit execution through the existing workflow engine.
-- The LLM never writes here directly: the API validates before persisting.

create table public.plan_drafts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  request text not null,
  status text not null default 'ready',
  plan jsonb not null default '{}'::jsonb,
  questions jsonb not null default '[]'::jsonb,
  answers jsonb not null default '[]'::jsonb,
  workflow_id uuid references public.workflows (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint plan_drafts_status_check check (
    status in ('needs_clarification', 'ready', 'executed', 'discarded')
  ),
  constraint plan_drafts_request_len check (char_length(request) between 3 and 2000),
  constraint plan_drafts_plan_object check (jsonb_typeof(plan) = 'object'),
  constraint plan_drafts_questions_array check (jsonb_typeof(questions) = 'array'),
  constraint plan_drafts_answers_array check (jsonb_typeof(answers) = 'array')
);

create index plan_drafts_user_idx
  on public.plan_drafts (user_id, created_at desc);

create trigger plan_drafts_set_updated_at
  before update on public.plan_drafts
  for each row execute function public.set_updated_at();

alter table public.plan_drafts enable row level security;

create policy plan_drafts_select_own
  on public.plan_drafts for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.plan_drafts from anon, authenticated;
