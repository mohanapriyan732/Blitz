-- M8: intelligent memory management.
-- Extends the M3 memories foundation without destructive changes:
--   * new categories (goal, project)
--   * origin (explicit / inferred / user_corrected) so corrections win
--   * archive and review/expiry timestamps
--   * a partial unique index making concurrent inferred extraction duplicate-safe
--   * per-user memory preferences (automatic extraction)

alter table public.memories drop constraint memories_kind_check;
alter table public.memories add constraint memories_kind_check check (
  kind in ('preference', 'fact', 'episodic', 'instruction', 'goal', 'project')
);

alter table public.memories
  add column origin text not null default 'explicit',
  add column archived_at timestamptz,
  add column expires_at timestamptz,
  add column review_at timestamptz;

alter table public.memories add constraint memories_origin_check check (
  origin in ('explicit', 'inferred', 'user_corrected')
);

comment on column public.memories.origin is
  'explicit (user stated), inferred (model-proposed, validated), user_corrected (user edit wins).';
comment on column public.memories.archived_at is
  'Hidden from retrieval but retained for the user; excluded from context.';

-- Two concurrent extractions of the same inference cannot both insert.
-- Manual/explicit duplicates remain allowed (users may intentionally repeat).
create unique index memories_user_inferred_content_unique
  on public.memories (user_id, lower(content))
  where deleted_at is null and archived_at is null and origin = 'inferred';

create index memories_user_archived_idx
  on public.memories (user_id, archived_at)
  where deleted_at is null;

create table public.memory_preferences (
  user_id uuid primary key references auth.users (id) on delete cascade,
  auto_extraction boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

comment on table public.memory_preferences is
  'Per-user memory settings. Writes go through FastAPI, reads are owner-scoped.';

create trigger memory_preferences_set_updated_at
  before update on public.memory_preferences
  for each row execute function public.set_updated_at();

alter table public.memory_preferences enable row level security;

create policy memory_preferences_select_own
  on public.memory_preferences for select
  to authenticated
  using (public.is_owner(user_id));

-- No client write policies: preferences are changed through FastAPI.
