-- M12: proactive intelligence.
-- Suggestions are derived from durable data, carry an auditable reason, are
-- deduplicated by stable keys and never execute an action. Push delivery reuses
-- the M9 notification outbox.

create table public.proactive_preferences (
  user_id uuid primary key references auth.users (id) on delete cascade,
  enabled boolean not null default true,
  calendar_suggestions boolean not null default true,
  approval_suggestions boolean not null default true,
  workflow_suggestions boolean not null default true,
  goal_suggestions boolean not null default true,
  quiet_hours_start time,
  quiet_hours_end time,
  max_per_day integer not null default 5,
  last_run_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint proactive_preferences_max_check check (max_per_day between 1 and 20)
);

create trigger proactive_preferences_set_updated_at
  before update on public.proactive_preferences
  for each row execute function public.set_updated_at();

alter table public.proactive_preferences enable row level security;

create policy proactive_preferences_select_own
  on public.proactive_preferences for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.proactive_preferences
  from anon, authenticated;

create table public.proactive_suggestions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  category text not null,
  title text not null,
  body text not null,
  reason text not null,
  dedupe_key text not null,
  status text not null default 'pending',
  workflow_id uuid references public.workflows (id) on delete set null,
  approval_id uuid references public.approval_requests (id) on delete set null,
  memory_id uuid references public.memories (id) on delete set null,
  expires_at timestamptz,
  notified_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint proactive_suggestions_unique unique (user_id, dedupe_key),
  constraint proactive_suggestions_category_check check (
    category in (
      'calendar_conflict', 'upcoming_event', 'approval_deadline',
      'workflow_attention', 'goal_follow_up', 'project_follow_up',
      'automation_upcoming'
    )
  ),
  constraint proactive_suggestions_status_check check (
    status in ('pending', 'dismissed', 'expired')
  ),
  constraint proactive_suggestions_title_len check (char_length(title) between 1 and 200),
  constraint proactive_suggestions_body_len check (char_length(body) <= 1000),
  constraint proactive_suggestions_reason_len check (char_length(reason) <= 500),
  constraint proactive_suggestions_key_len check (char_length(dedupe_key) <= 200)
);

create index proactive_suggestions_user_idx
  on public.proactive_suggestions (user_id, status, created_at desc);

create trigger proactive_suggestions_set_updated_at
  before update on public.proactive_suggestions
  for each row execute function public.set_updated_at();

alter table public.proactive_suggestions enable row level security;

create policy proactive_suggestions_select_own
  on public.proactive_suggestions for select
  to authenticated
  using (public.is_owner(user_id));

revoke insert, update, delete on table public.proactive_suggestions
  from anon, authenticated;

-- One more notification category (proactive suggestions).
alter table public.notifications drop constraint notifications_type_check;
alter table public.notifications add constraint notifications_type_check check (
  type in (
    'approval_required', 'workflow_completed', 'workflow_failed',
    'automation_executed', 'automation_skipped', 'automation_failed',
    'system_alert', 'proactive_suggestion'
  )
);

alter table public.notification_preferences
  add column proactive boolean not null default true;
