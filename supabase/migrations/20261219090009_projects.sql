-- M14: long-running autonomous projects.
-- A project is a durable, user-owned task graph. Progress is made only by the
-- bounded signed project tick (or explicit user actions); nothing runs in an
-- in-memory worker. Completion requires explicit verification, never inference.

create table public.projects (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null,
  goal text not null,
  constraints text[] not null default '{}',
  status text not null default 'active',
  completion_criteria text not null default '',
  checkpoint jsonb not null default '{}'::jsonb,
  verification_note text,
  verified_at timestamptz,
  lease_token uuid,
  lease_expires_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  finished_at timestamptz,
  constraint projects_id_user_unique unique (id, user_id),
  constraint projects_status_check check (
    status in ('active', 'paused', 'completed', 'cancelled')
  ),
  constraint projects_title_len check (char_length(title) between 1 and 200),
  constraint projects_goal_len check (char_length(goal) between 3 and 2000),
  constraint projects_criteria_len check (char_length(completion_criteria) <= 2000),
  constraint projects_checkpoint_object check (jsonb_typeof(checkpoint) = 'object')
);

create index projects_user_idx on public.projects (user_id, created_at desc);
create index projects_tick_idx on public.projects (created_at) where status = 'active';

create trigger projects_set_updated_at
  before update on public.projects
  for each row execute function public.set_updated_at();

alter table public.projects enable row level security;

create policy projects_select_own
  on public.projects for select to authenticated using (public.is_owner(user_id));

revoke insert, update, delete on table public.projects from anon, authenticated;

create table public.project_milestones (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null,
  sequence integer not null,
  status text not null default 'pending',
  completion_criteria text not null default '',
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint project_milestones_project_fk
    foreign key (project_id, user_id) references public.projects (id, user_id)
    on delete cascade,
  constraint project_milestones_id_project_unique unique (id, project_id),
  constraint project_milestones_project_sequence_unique unique (project_id, sequence),
  constraint project_milestones_status_check check (
    status in ('pending', 'active', 'completed', 'cancelled')
  ),
  constraint project_milestones_title_len check (char_length(title) between 1 and 200)
);

create index project_milestones_project_idx
  on public.project_milestones (project_id, sequence);

create trigger project_milestones_set_updated_at
  before update on public.project_milestones
  for each row execute function public.set_updated_at();

alter table public.project_milestones enable row level security;

create policy project_milestones_select_own
  on public.project_milestones for select to authenticated using (public.is_owner(user_id));

revoke insert, update, delete on table public.project_milestones from anon, authenticated;

create table public.project_tasks (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  milestone_id uuid,
  title text not null,
  description text not null default '',
  kind text not null default 'manual',
  status text not null default 'pending',
  depends_on uuid[] not null default '{}',
  agent_run_id uuid references public.agent_runs (id) on delete set null,
  workflow_id uuid references public.workflows (id) on delete set null,
  requires_approval boolean not null default false,
  approval_note text,
  approved_at timestamptz,
  attempt_count integer not null default 0,
  max_attempts integer not null default 3,
  last_error text,
  completion_note text,
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint project_tasks_project_fk
    foreign key (project_id, user_id) references public.projects (id, user_id)
    on delete cascade,
  constraint project_tasks_milestone_fk
    foreign key (milestone_id, project_id)
    references public.project_milestones (id, project_id) on delete set null,
  constraint project_tasks_kind_check check (kind in ('manual', 'agent')),
  constraint project_tasks_status_check check (
    status in (
      'pending', 'ready', 'running', 'waiting_approval', 'waiting_input',
      'blocked', 'completed', 'failed', 'cancelled'
    )
  ),
  constraint project_tasks_title_len check (char_length(title) between 1 and 200),
  constraint project_tasks_description_len check (char_length(description) <= 4000),
  constraint project_tasks_attempts_check check (attempt_count >= 0 and max_attempts between 1 and 5),
  constraint project_tasks_error_len check (last_error is null or char_length(last_error) <= 500)
);

create index project_tasks_project_idx
  on public.project_tasks (project_id, created_at);
create index project_tasks_status_idx
  on public.project_tasks (project_id, status);

create trigger project_tasks_set_updated_at
  before update on public.project_tasks
  for each row execute function public.set_updated_at();

alter table public.project_tasks enable row level security;

create policy project_tasks_select_own
  on public.project_tasks for select to authenticated using (public.is_owner(user_id));

revoke insert, update, delete on table public.project_tasks from anon, authenticated;

-- Project memory + execution history (append-only).
create table public.project_events (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  kind text not null,
  actor text not null default 'system',
  task_id uuid,
  detail text not null default '',
  created_at timestamptz not null default now(),
  constraint project_events_project_fk
    foreign key (project_id, user_id) references public.projects (id, user_id)
    on delete cascade,
  constraint project_events_kind_check check (
    kind in (
      'created', 'updated', 'task_added', 'milestone_added', 'task_started',
      'task_completed', 'task_failed', 'task_blocked', 'task_approved',
      'task_retried', 'note', 'paused', 'resumed', 'cancelled', 'verified',
      'tick'
    )
  ),
  constraint project_events_actor_check check (actor in ('user', 'system', 'agent')),
  constraint project_events_detail_len check (char_length(detail) <= 2000)
);

create index project_events_project_idx
  on public.project_events (project_id, created_at desc);

alter table public.project_events enable row level security;

create policy project_events_select_own
  on public.project_events for select to authenticated using (public.is_owner(user_id));

revoke insert, update, delete on table public.project_events from anon, authenticated;
