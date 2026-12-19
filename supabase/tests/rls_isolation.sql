-- BLITZ RLS isolation suite.
--
-- Runs against a fully migrated Supabase database:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/tests/rls_isolation.sql
--
-- Everything happens in one transaction and is rolled back at the end.
-- Any failed assertion raises an exception and aborts the script.

begin;

create schema blitz_test;
grant usage on schema blitz_test to anon, authenticated, service_role;

create function blitz_test.assert(condition boolean, message text)
returns void
language plpgsql
as $$
begin
  if condition is not true then
    raise exception 'ASSERTION FAILED: %', message;
  end if;
end;
$$;

-- Executes a statement that must fail with a specific SQLSTATE.
create function blitz_test.expect_error(statement text, expected_state text, message text)
returns void
language plpgsql
as $$
begin
  begin
    execute statement;
  exception when others then
    if sqlstate <> expected_state then
      raise exception 'ASSERTION FAILED: % (expected SQLSTATE %, got % - %)',
        message, expected_state, sqlstate, sqlerrm;
    end if;
    return;
  end;
  raise exception 'ASSERTION FAILED: % (statement unexpectedly succeeded)', message;
end;
$$;

-- ---------------------------------------------------------------------------
-- Fixtures: two Supabase auth users. The on_auth_user_created trigger must
-- create their profiles.
-- ---------------------------------------------------------------------------
insert into auth.users (
  instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
  raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
  confirmation_token, email_change, email_change_token_new, recovery_token
) values
  (
    '00000000-0000-0000-0000-000000000000',
    '11111111-1111-4111-8111-111111111111',
    'authenticated', 'authenticated', 'alice@example.com', '', now(),
    '{"provider":"email","providers":["email"]}', '{}', now(), now(),
    '', '', '', ''
  ),
  (
    '00000000-0000-0000-0000-000000000000',
    '22222222-2222-4222-8222-222222222222',
    'authenticated', 'authenticated', 'bob@example.com', '', now(),
    '{"provider":"email","providers":["email"]}', '{}', now(), now(),
    '', '', '', ''
  );

select blitz_test.assert(
  (select count(*) from public.profiles
    where id in ('11111111-1111-4111-8111-111111111111',
                 '22222222-2222-4222-8222-222222222222')) = 2,
  'profiles are auto-created for new auth users'
);

-- Seed application data as the migration/owner role (bypasses RLS).
insert into public.devices (id, user_id, device_name, fcm_token) values
  ('aaaaaaaa-0000-4000-8000-000000000004', '11111111-1111-4111-8111-111111111111', 'Alice phone', 'fcm-alice'),
  ('bbbbbbbb-0000-4000-8000-000000000004', '22222222-2222-4222-8222-222222222222', 'Bob phone', 'fcm-bob');

insert into public.conversations (id, user_id, title) values
  ('aaaaaaaa-0000-4000-8000-000000000001', '11111111-1111-4111-8111-111111111111', 'Alice conversation'),
  ('bbbbbbbb-0000-4000-8000-000000000001', '22222222-2222-4222-8222-222222222222', 'Bob conversation');

insert into public.messages (id, conversation_id, user_id, role, content) values
  ('aaaaaaaa-0000-4000-8000-000000000002', 'aaaaaaaa-0000-4000-8000-000000000001', '11111111-1111-4111-8111-111111111111', 'user', 'Hello from Alice'),
  ('bbbbbbbb-0000-4000-8000-000000000002', 'bbbbbbbb-0000-4000-8000-000000000001', '22222222-2222-4222-8222-222222222222', 'user', 'Hello from Bob');

insert into public.memories (id, user_id, kind, content, source) values
  ('aaaaaaaa-0000-4000-8000-000000000003', '11111111-1111-4111-8111-111111111111', 'preference', 'Alice prefers tea', 'manual'),
  ('bbbbbbbb-0000-4000-8000-000000000003', '22222222-2222-4222-8222-222222222222', 'fact', 'Bob works at Acme', 'manual');

insert into public.memory_preferences (user_id, auto_extraction) values
  ('11111111-1111-4111-8111-111111111111', true),
  ('22222222-2222-4222-8222-222222222222', false);

insert into public.provider_usage (user_id, provider, model, task_class, status) values
  ('11111111-1111-4111-8111-111111111111', 'fake', 'fake-model', 'chat', 'succeeded');

insert into public.tool_permissions (user_id, tool_id, decision) values
  ('11111111-1111-4111-8111-111111111111', 'system.get_current_time', 'allowed'),
  ('22222222-2222-4222-8222-222222222222', 'system.get_current_time', 'allowed');

insert into public.tool_execution_records
  (user_id, request_id, tool_id, tool_version, argument_hash,
   permission_decision, status, started_at, finished_at, duration_ms)
values
  ('11111111-1111-4111-8111-111111111111', gen_random_uuid(),
   'system.get_current_time', '1.0.0', repeat('a', 64),
   'allowed', 'succeeded', now(), now(), 1);

insert into public.tool_audit_logs
  (user_id, request_id, tool_id, tool_version, argument_hash,
   permission_decision, approval_required, status, started_at, finished_at,
   duration_ms)
values
  ('11111111-1111-4111-8111-111111111111', gen_random_uuid(),
   'system.get_current_time', '1.0.0', repeat('a', 64),
   'allowed', false, 'succeeded', now(), now(), 1);

insert into public.workflows (id, user_id, title, status, plan) values
  ('cccccccc-0000-4000-8000-000000000001',
   '11111111-1111-4111-8111-111111111111', 'Alice workflow', 'running', '{}');

insert into public.workflow_steps
  (id, workflow_id, user_id, sequence_number, tool_id, tool_version,
   argument_hash, status)
values
  ('cccccccc-0000-4000-8000-000000000002',
   'cccccccc-0000-4000-8000-000000000001',
   '11111111-1111-4111-8111-111111111111', 1, 'system.get_current_time',
   '1.0.0', repeat('b', 64), 'running');

insert into public.workflow_executions (id, workflow_id, user_id, status) values
  ('cccccccc-0000-4000-8000-000000000003',
   'cccccccc-0000-4000-8000-000000000001',
   '11111111-1111-4111-8111-111111111111', 'running');

insert into public.approval_requests
  (user_id, workflow_id, workflow_execution_id, workflow_step_id, tool_id,
   tool_version, argument_hash, action_summary, expires_at)
values
  ('11111111-1111-4111-8111-111111111111',
   'cccccccc-0000-4000-8000-000000000001',
   'cccccccc-0000-4000-8000-000000000003',
   'cccccccc-0000-4000-8000-000000000002',
   'system.get_current_time', '1.0.0', repeat('b', 64), 'Run tool',
   now() + interval '1 day');

insert into public.notifications (user_id, type, title) values
  ('11111111-1111-4111-8111-111111111111', 'workflow_completed', 'Alice notification');

insert into public.device_commands
  (user_id, device_id, tool_id, idempotency_key, expires_at)
values
  ('11111111-1111-4111-8111-111111111111',
   'aaaaaaaa-0000-4000-8000-000000000004',
   'device.reminder.create', 'rls-cmd', now() + interval '1 hour');

insert into public.dispatch_replays (nonce, expires_at) values
  ('rls-nonce', now() + interval '1 hour');

insert into public.automations
  (id, user_id, workflow_id, title, kind, schedule, timezone, next_run_at)
values
  ('dddddddd-0000-4000-8000-000000000001',
   '11111111-1111-4111-8111-111111111111',
   'cccccccc-0000-4000-8000-000000000001',
   'Alice automation', 'recurring', '{"freq":"daily","hour":12,"minute":0}',
   'UTC', now() + interval '1 hour');

insert into public.scheduled_occurrences
  (automation_id, user_id, occurrence_at, idempotency_key)
values
  ('dddddddd-0000-4000-8000-000000000001',
   '11111111-1111-4111-8111-111111111111',
   now() + interval '1 hour', 'rls-occurrence');

-- ---------------------------------------------------------------------------
-- Alice: sees only her rows.
-- ---------------------------------------------------------------------------
set role authenticated;
select set_config('request.jwt.claim.sub', '11111111-1111-4111-8111-111111111111', false);
select set_config('request.jwt.claims', '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated","aud":"authenticated"}', false);

select blitz_test.assert((select count(*) from public.profiles) = 1, 'Alice sees exactly one profile');
select blitz_test.assert((select id from public.profiles) = '11111111-1111-4111-8111-111111111111'::uuid, 'Alice sees her own profile');
select blitz_test.assert((select count(*) from public.devices) = 1, 'Alice sees exactly one device');
select blitz_test.assert((select count(*) from public.conversations) = 1, 'Alice sees exactly one conversation');
select blitz_test.assert((select count(*) from public.messages) = 1, 'Alice sees exactly one message');
select blitz_test.assert((select count(*) from public.memories) = 1, 'Alice sees exactly one memory');
select blitz_test.assert((select count(*) from public.memory_preferences) = 1, 'Alice sees exactly one memory preference');
select blitz_test.assert((select count(*) from public.memory_preferences where user_id = '22222222-2222-4222-8222-222222222222') = 0, 'Alice cannot read Bob memory preferences');

select blitz_test.assert((select count(*) from public.profiles where id = '22222222-2222-4222-8222-222222222222') = 0, 'Alice cannot read Bob profile');
select blitz_test.assert((select count(*) from public.devices where user_id = '22222222-2222-4222-8222-222222222222') = 0, 'Alice cannot read Bob devices');
select blitz_test.assert((select count(*) from public.conversations where user_id = '22222222-2222-4222-8222-222222222222') = 0, 'Alice cannot read Bob conversations');
select blitz_test.assert((select count(*) from public.messages where user_id = '22222222-2222-4222-8222-222222222222') = 0, 'Alice cannot read Bob messages');
select blitz_test.assert((select count(*) from public.memories where user_id = '22222222-2222-4222-8222-222222222222') = 0, 'Alice cannot read Bob memories');
select blitz_test.assert((select count(*) from public.provider_usage) = 0, 'Alice cannot read provider usage');
select blitz_test.assert((select count(*) from public.tool_permissions) = 1, 'Alice sees only her tool permission');
select blitz_test.assert((select count(*) from public.tool_audit_logs) = 1, 'Alice reads her own audit rows');
select blitz_test.expect_error(
  'select * from public.tool_execution_records',
  '42501', 'execution records are service-only');
select blitz_test.expect_error(
  $q$insert into public.tool_permissions (user_id, tool_id, decision)
     values ('11111111-1111-4111-8111-111111111111', 'test.echo', 'allowed')$q$,
  '42501', 'clients cannot write permissions directly');
select blitz_test.assert((select count(*) from public.workflows) = 1, 'Alice sees her workflow');
select blitz_test.assert((select count(*) from public.workflow_steps) = 1, 'Alice sees her workflow steps');
select blitz_test.assert((select count(*) from public.workflow_executions) = 1, 'Alice sees her executions');
select blitz_test.assert((select count(*) from public.approval_requests) = 1, 'Alice sees her approvals');
select blitz_test.assert((select count(*) from public.notifications) = 1, 'Alice sees her notifications');
select blitz_test.assert((select count(*) from public.device_commands) = 1, 'Alice sees her device commands');
select blitz_test.expect_error(
  'select * from public.dispatch_replays',
  '42501', 'clients cannot read replay protection records');
select blitz_test.assert((select count(*) from public.automations) = 1, 'Alice sees her automation');
select blitz_test.assert((select count(*) from public.scheduled_occurrences) = 1, 'Alice sees her occurrence');
select blitz_test.expect_error(
  $q$insert into public.workflows (user_id, title) values ('11111111-1111-4111-8111-111111111111', 'direct')$q$,
  '42501', 'clients cannot create workflows directly');
select blitz_test.expect_error(
  $q$update public.approval_requests set status = 'approved'$q$,
  '42501', 'clients cannot decide approvals directly');

-- Direct client writes are denied by RLS (no write policies).
select blitz_test.expect_error(
  $q$insert into public.memories (user_id, kind, content, source)
     values ('11111111-1111-4111-8111-111111111111', 'fact', 'direct write', 'manual')$q$,
  '42501', 'Alice cannot insert memories directly');
select blitz_test.expect_error(
  $q$insert into public.memory_preferences (user_id, auto_extraction)
     values ('11111111-1111-4111-8111-111111111111', false)$q$,
  '42501', 'Alice cannot change memory preferences directly');
select blitz_test.expect_error(
  $q$insert into public.conversations (user_id, title)
     values ('11111111-1111-4111-8111-111111111111', 'direct write')$q$,
  '42501', 'Alice cannot insert conversations directly');
select blitz_test.expect_error(
  $q$insert into public.devices (user_id, device_name)
     values ('11111111-1111-4111-8111-111111111111', 'direct write')$q$,
  '42501', 'Alice cannot insert devices directly');
select blitz_test.expect_error(
  $q$insert into public.messages (conversation_id, user_id, role, content)
     values ('aaaaaaaa-0000-4000-8000-000000000001', '11111111-1111-4111-8111-111111111111', 'user', 'direct write')$q$,
  '42501', 'Alice cannot insert messages directly');

-- Updates and deletes silently affect zero rows (no policies).
update public.memories set content = 'hacked' where user_id = '11111111-1111-4111-8111-111111111111';
update public.conversations set title = 'hacked' where user_id = '11111111-1111-4111-8111-111111111111';
update public.profiles set daily_ai_request_limit = 999999 where id = '11111111-1111-4111-8111-111111111111';
delete from public.memories where user_id = '11111111-1111-4111-8111-111111111111';

reset role;

select blitz_test.assert((select content from public.memories where id = 'aaaaaaaa-0000-4000-8000-000000000003') = 'Alice prefers tea', 'Alice cannot update memories directly');
select blitz_test.assert((select title from public.conversations where id = 'aaaaaaaa-0000-4000-8000-000000000001') = 'Alice conversation', 'Alice cannot update conversations directly');
select blitz_test.assert((select daily_ai_request_limit from public.profiles where id = '11111111-1111-4111-8111-111111111111') is null, 'Alice cannot raise her own AI quota');
select blitz_test.assert(exists (select 1 from public.memories where id = 'aaaaaaaa-0000-4000-8000-000000000003'), 'Alice cannot delete memories directly');

-- ---------------------------------------------------------------------------
-- Bob: sees only his rows.
-- ---------------------------------------------------------------------------
set role authenticated;
select set_config('request.jwt.claim.sub', '22222222-2222-4222-8222-222222222222', false);
select set_config('request.jwt.claims', '{"sub":"22222222-2222-4222-8222-222222222222","role":"authenticated","aud":"authenticated"}', false);

select blitz_test.assert((select count(*) from public.profiles) = 1, 'Bob sees exactly one profile');
select blitz_test.assert((select id from public.profiles) = '22222222-2222-4222-8222-222222222222'::uuid, 'Bob sees his own profile');
select blitz_test.assert((select count(*) from public.conversations) = 1, 'Bob sees exactly one conversation');
select blitz_test.assert((select count(*) from public.memories where user_id = '11111111-1111-4111-8111-111111111111') = 0, 'Bob cannot read Alice memories');
select blitz_test.assert((select count(*) from public.memory_preferences where user_id = '11111111-1111-4111-8111-111111111111') = 0, 'Bob cannot read Alice memory preferences');
select blitz_test.assert((select count(*) from public.messages where user_id = '11111111-1111-4111-8111-111111111111') = 0, 'Bob cannot read Alice messages');
select blitz_test.assert((select count(*) from public.tool_permissions) = 1, 'Bob sees only his tool permission');
select blitz_test.assert((select count(*) from public.tool_audit_logs) = 0, 'Bob cannot read Alice audit rows');
select blitz_test.assert((select count(*) from public.workflows) = 0, 'Bob cannot read Alice workflows');
select blitz_test.assert((select count(*) from public.workflow_steps) = 0, 'Bob cannot read Alice steps');
select blitz_test.assert((select count(*) from public.workflow_executions) = 0, 'Bob cannot read Alice executions');
select blitz_test.assert((select count(*) from public.approval_requests) = 0, 'Bob cannot read Alice approvals');
select blitz_test.assert((select count(*) from public.notifications) = 0, 'Bob cannot read Alice notifications');
select blitz_test.assert((select count(*) from public.device_commands) = 0, 'Bob cannot read Alice device commands');
select blitz_test.assert((select count(*) from public.automations) = 0, 'Bob cannot read Alice automations');
select blitz_test.assert((select count(*) from public.scheduled_occurrences) = 0, 'Bob cannot read Alice occurrences');

reset role;

-- ---------------------------------------------------------------------------
-- Anon: no access to user data.
-- ---------------------------------------------------------------------------
set role anon;
select set_config('request.jwt.claim.sub', '', false);
select set_config('request.jwt.claims', '', false);

select blitz_test.assert((select count(*) from public.profiles) = 0, 'anon sees no profiles');
select blitz_test.assert((select count(*) from public.devices) = 0, 'anon sees no devices');
select blitz_test.assert((select count(*) from public.conversations) = 0, 'anon sees no conversations');
select blitz_test.assert((select count(*) from public.messages) = 0, 'anon sees no messages');
select blitz_test.assert((select count(*) from public.memories) = 0, 'anon sees no memories');
select blitz_test.assert((select count(*) from public.memory_preferences) = 0, 'anon sees no memory preferences');
select blitz_test.assert((select count(*) from public.provider_usage) = 0, 'anon sees no provider usage');
select blitz_test.assert((select count(*) from public.tool_permissions) = 0, 'anon sees no tool permissions');
select blitz_test.expect_error(
  'select * from public.tool_audit_logs',
  '42501', 'anon cannot read audit logs');
select blitz_test.assert((select count(*) from public.workflows) = 0, 'anon sees no workflows');
select blitz_test.assert((select count(*) from public.approval_requests) = 0, 'anon sees no approvals');
select blitz_test.assert((select count(*) from public.notifications) = 0, 'anon sees no notifications');
select blitz_test.assert((select count(*) from public.device_commands) = 0, 'anon sees no device commands');
select blitz_test.assert((select count(*) from public.automations) = 0, 'anon sees no automations');
select blitz_test.expect_error(
  'select * from public.dispatch_replays',
  '42501', 'anon cannot read replay protection records');

reset role;

-- ---------------------------------------------------------------------------
-- service_role bypasses RLS. This is why backend code must scope by user_id.
-- ---------------------------------------------------------------------------
set role service_role;

select blitz_test.assert((select count(*) from public.profiles) = 2, 'service_role sees all profiles (ownership must be enforced in code)');
select blitz_test.assert((select count(*) from public.memory_preferences) = 2, 'service_role sees memory preferences (ownership must be enforced in code)');
select blitz_test.assert((select count(*) from public.conversations) = 2, 'service_role sees all conversations (ownership must be enforced in code)');
select blitz_test.assert((select count(*) from public.provider_usage) = 1, 'service_role can read provider usage');
select blitz_test.assert((select count(*) from public.tool_permissions) = 2, 'service_role sees all tool permissions');
select blitz_test.assert((select count(*) from public.tool_execution_records) = 1, 'service_role sees execution records');
select blitz_test.assert((select count(*) from public.tool_audit_logs) = 1, 'service_role sees audit logs');
select blitz_test.assert((select count(*) from public.workflows) = 1, 'service_role sees workflows');
select blitz_test.assert((select count(*) from public.approval_requests) = 1, 'service_role sees approvals');
select blitz_test.assert((select count(*) from public.notifications) = 1, 'service_role sees notifications');
select blitz_test.assert((select count(*) from public.device_commands) = 1, 'service_role sees device commands');
select blitz_test.assert((select count(*) from public.dispatch_replays) = 1, 'service_role sees replay records');
select blitz_test.expect_error(
  $q$update public.tool_audit_logs set status = 'failed'$q$,
  '42501', 'service_role cannot update audit logs');
select blitz_test.expect_error(
  'delete from public.tool_audit_logs',
  '42501', 'service_role cannot delete audit logs');

reset role;

-- Even a role that somehow kept the privilege is blocked by the guard trigger.
select blitz_test.expect_error(
  $q$update public.tool_audit_logs set status = 'failed'$q$,
  'P0001', 'the audit guard trigger blocks owner mutation');

-- ---------------------------------------------------------------------------
-- Soft-deleted memories disappear from client reads.
-- ---------------------------------------------------------------------------
update public.memories set deleted_at = now() where id = 'aaaaaaaa-0000-4000-8000-000000000003';

set role authenticated;
select set_config('request.jwt.claim.sub', '11111111-1111-4111-8111-111111111111', false);
select set_config('request.jwt.claims', '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated","aud":"authenticated"}', false);
select blitz_test.assert((select count(*) from public.memories) = 0, 'soft-deleted memories are hidden from clients');
reset role;

-- ---------------------------------------------------------------------------
-- Ownership integrity: child rows cannot point at another user's parent.
-- ---------------------------------------------------------------------------
select blitz_test.expect_error(
  $q$insert into public.messages (conversation_id, user_id, role, content)
     values ('bbbbbbbb-0000-4000-8000-000000000001', '11111111-1111-4111-8111-111111111111', 'user', 'spoofed owner')$q$,
  '23503', 'a message owner must match the conversation owner');

select blitz_test.expect_error(
  $q$insert into public.memories (user_id, kind, content, source, source_message_id)
     values ('11111111-1111-4111-8111-111111111111', 'fact', 'provenance spoof', 'conversation', 'bbbbbbbb-0000-4000-8000-000000000002')$q$,
  '23503', 'memory provenance must belong to the same user');

select blitz_test.expect_error(
  $q$insert into public.devices (user_id, device_name, fcm_token)
     values ('22222222-2222-4222-8222-222222222222', 'duplicate token', 'fcm-alice')$q$,
  '23505', 'FCM tokens are unique across devices');

rollback;
