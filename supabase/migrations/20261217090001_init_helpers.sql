-- 0001: shared helper functions used by later migrations.
-- All objects live in the public schema and are owned by the migration role.

-- Maintains updated_at on mutable tables.
create or replace function public.set_updated_at()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

comment on function public.set_updated_at() is
  'Trigger helper: sets NEW.updated_at to now() before UPDATE.';

-- Ownership predicate for RLS policies.
-- Uses the JWT-derived auth.uid(); never trusts client-supplied ids.
create or replace function public.is_owner(row_user_id uuid)
returns boolean
language sql
stable
security invoker
set search_path = ''
as $$
  select (select auth.uid()) = row_user_id;
$$;

comment on function public.is_owner(uuid) is
  'True when the authenticated JWT subject equals row_user_id.';

-- Policy evaluation runs as the caller, so authenticated needs EXECUTE.
grant execute on function public.is_owner(uuid) to authenticated, service_role;
