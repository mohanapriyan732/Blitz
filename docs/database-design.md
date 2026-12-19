# BLITZ Database Design

Status: Phase 0 design. The DDL sketches below are design artifacts; the first
real migration lands in milestone M1.

Related: [Architecture](./architecture.md) · [Security model](./security-model.md) ·
[Execution engine](./execution-engine.md)

---

## 1. Principles and conventions

1. **PostgreSQL (Supabase) is the source of truth** for users, conversations,
   memory, automations, schedules, workflow state, approvals and audit.
2. **Every user-owned row carries `user_id`** and is protected by Row Level
   Security (RLS). Default is deny.
3. **Timestamps are `timestamptz` in UTC.** The user's IANA timezone lives on
   `profiles` and on schedules; conversion happens in scheduler code, never by
   storing local times.
4. **Statuses are `text` + `CHECK` constraints**, not PostgreSQL enums. This
   keeps migrations forward-only and cheap while still rejecting invalid
   states. The canonical state machines are in
   [execution-engine.md](./execution-engine.md).
5. **Flexible payloads are `jsonb` validated at the edge** by Pydantic models
   (cloud) or shared JSON Schema (`shared/contracts`). The database stores them
   but does not try to encode business rules in JSON.
6. **Primary keys are `uuid`** (`gen_random_uuid()`). Client-visible ids are
   opaque.
7. **`created_at` / `updated_at`** exist on mutable tables, maintained by a
   single `set_updated_at()` trigger. Append-only tables have `created_at`
   only.
8. **Ownership integrity**: child tables use composite foreign keys such as
   `(automation_id, user_id) REFERENCES automations (id, user_id)` so a row can
   never point at another user's parent. Parent tables declare a
   `UNIQUE (id, user_id)` key to support this.
9. **Only the backend mutates consequential state.** The Android client reads
   its own rows through PostgREST where useful, but writes go through FastAPI
   (or the Auth service). RLS is defense-in-depth, not the only gate.
10. **Auth identities live in `auth.users`** (Supabase-managed). `profiles` is
    a 1:1 extension keyed by the same id.

### Extensions

- `pgcrypto` (UUIDs, hashing helpers) - available by default.
- `pgvector` - memory embeddings (optional at first; schema allows `NULL`).
- `pg_cron`, `pg_net` - scheduler tick and dispatch (Supabase-managed).

## 2. Entity relationship overview

```mermaid
erDiagram
    auth_users ||--|| profiles : has
    auth_users ||--o{ devices : registers
    auth_users ||--o{ conversations : owns
    conversations ||--o{ messages : contains
    auth_users ||--o{ memories : owns
    auth_users ||--o{ automations : defines
    automations ||--o{ automation_steps : templates
    automations ||--o{ scheduled_jobs : materializes
    scheduled_jobs ||--o| workflow_executions : dispatches
    workflow_executions ||--o{ task_executions : attempts
    workflow_executions ||--o{ approval_requests : pauses_for
    approval_requests ||--o| tool_audit_logs : authorizes
    task_executions ||--o{ tool_audit_logs : records
    task_executions ||--o{ device_commands : issues
    devices ||--o{ device_commands : receives
    auth_users ||--o{ notifications : receives
    auth_users ||--o{ integrations : connects
    integrations ||--|| integration_credentials : secures
    auth_users ||--o{ tool_permissions : grants
    auth_users ||--o{ provider_usage : consumes
```

## 3. Table catalog

Legend: PK primary key, FK foreign key, UQ unique, IX indexed.

### 3.1 Identity and devices

#### `profiles`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | FK `auth.users(id)` ON DELETE CASCADE |
| `display_name` | text | |
| `timezone` | text NOT NULL DEFAULT `'UTC'` | IANA name, validated in app |
| `locale` | text NOT NULL DEFAULT `'en'` | |
| `preferences` | jsonb NOT NULL DEFAULT `'{}'` | tone, notification prefs |
| `daily_ai_request_limit` | integer | NULL = system default |
| `created_at`, `updated_at` | timestamptz | |

Created automatically by an `handle_new_user()` trigger on `auth.users`.

#### `devices`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | IX |
| `device_name` | text NOT NULL | |
| `platform` | text NOT NULL DEFAULT `'android'` | CHECK android/web/ios |
| `app_version`, `android_sdk` | text/integer | diagnostics |
| `fcm_token` | text | UQ partial where not null |
| `fcm_token_updated_at` | timestamptz | |
| `timezone` | text | last reported device tz |
| `last_seen_at` | timestamptz | |
| `is_active` | boolean NOT NULL DEFAULT true | |
| `created_at`, `updated_at` | timestamptz | |

One user may have many devices. Device commands target a specific device.

### 3.2 Conversations

#### `conversations`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | IX with `last_message_at DESC` |
| `title` | text | generated from first message |
| `last_message_at` | timestamptz | |
| `archived_at` | timestamptz | NULL = active |
| `created_at`, `updated_at` | timestamptz | |

#### `messages`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `conversation_id` | uuid FK conversations CASCADE | IX `(conversation_id, created_at)` |
| `user_id` | uuid FK auth.users | |
| `role` | text NOT NULL | CHECK user/assistant/system/tool |
| `content` | text NOT NULL | user-visible text |
| `content_json` | jsonb | structured blocks, tool traces |
| `client_message_id` | text | UQ `(conversation_id, client_message_id)` partial - retry dedupe |
| `provider`, `model` | text | which model produced an assistant message |
| `token_count` | integer | |
| `reply_to_message_id` | uuid NULL FK messages | assistant replies: the user message answered; UQ `(conversation_id, reply_to_message_id)` partial |
| `created_at` | timestamptz | immutable |

Messages are immutable. Edits are new messages; deletions are user-initiated
via API and cascade only where policy allows.

### 3.3 Memory

#### `memories`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | IX |
| `kind` | text NOT NULL | CHECK preference/fact/episodic/instruction/goal/project |
| `content` | text NOT NULL | concise, user-readable statement |
| `embedding` | vector(768) NULL | pgvector; model documented in metadata |
| `importance` | smallint NOT NULL DEFAULT 3 | CHECK 1..5 |
| `confidence` | numeric(3,2) | 0..1; inferred rows start at 0.6, corrections 1.0 |
| `source` | text NOT NULL | CHECK conversation/manual/tool/import |
| `origin` | text NOT NULL DEFAULT `explicit` | explicit/inferred/user_corrected |
| `source_message_id` | uuid FK messages SET NULL | provenance |
| `metadata` | jsonb NOT NULL DEFAULT `'{}'` | tags; `corrected_from` after a correction |
| `content_tsv` | tsvector generated | keyword search (M3); GIN indexed |
| `last_accessed_at` | timestamptz | updated when a memory is injected into context |
| `archived_at` | timestamptz | hidden from retrieval, retained for the user |
| `expires_at`, `review_at` | timestamptz | optional lifecycle hints |
| `deleted_at` | timestamptz | soft delete; excluded from retrieval |
| `created_at`, `updated_at` | timestamptz | |

Indexes: `(user_id, deleted_at)`, `(user_id, archived_at)`, and a partial
unique index `(user_id, lower(content))` for active inferred rows (concurrent
extraction cannot insert the same inference twice; explicit duplicates remain
allowed). The `embedding` column and its HNSW index are staged for the future
semantic-retrieval milestone (keeps M1 runnable without pgvector).

Deletion: user-initiated soft delete marks `deleted_at` immediately (no further
retrieval/use), and the API also exposes a permanent delete. Archive is distinct:
the row is retained and visible in the archived filter but never enters context.
A nightly purge hard-deletes soft-deleted rows older than 30 days. The audit log
keeps a tombstone entry without content. `clear all` soft-deletes every row of
the caller and is excluded from retrieval immediately.

#### `memory_preferences`

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid PK FK auth.users | one row per user |
| `auto_extraction` | boolean NOT NULL DEFAULT true | user-controlled switch |
| `created_at`, `updated_at` | timestamptz | |

RLS: owner-only `select`; no client write policy (FastAPI owns writes), matching
`memories`.

### 3.4 Automations and schedules

#### `automations`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | UQ `(id, user_id)` for composite FKs |
| `user_id` | uuid FK auth.users | |
| `name` | text NOT NULL | |
| `description` | text | |
| `enabled` | boolean NOT NULL DEFAULT true | pause without deleting |
| `recurrence` | text | iCalendar RRULE; NULL = one-off |
| `timezone` | text NOT NULL | IANA, snapshotted from profile at creation |
| `next_run_at` | timestamptz | scheduling cursor (UTC), maintained by scheduler |
| `retry_policy` | jsonb NOT NULL DEFAULT `'{}'` | max attempts, base delay |
| `notification_policy` | jsonb NOT NULL DEFAULT `'{}'` | when to notify |
| `created_at`, `updated_at` | timestamptz | |

Invariant: at most one non-terminal `scheduled_jobs` row per automation
(enforced by partial unique index). Recurring automations materialize their
next occurrence; the following one is created when the current one reaches a
terminal state.

#### `automation_steps` (workflow template)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `automation_id` | uuid | composite FK `(automation_id, user_id)` |
| `user_id` | uuid FK auth.users | |
| `step_index` | integer NOT NULL | UQ `(automation_id, step_index)` |
| `name` | text NOT NULL | |
| `kind` | text NOT NULL | CHECK agent/tool/device_action/approval_gate/condition |
| `tool_name` | text | registry name when kind = tool/device_action |
| `config` | jsonb NOT NULL DEFAULT `'{}'` | validated against the tool schema |
| `on_failure` | text NOT NULL DEFAULT `'retry'` | CHECK retry/fail/skip |
| `max_attempts` | integer NOT NULL DEFAULT 3 | |
| `timeout_seconds` | integer NOT NULL DEFAULT 120 | |
| `created_at`, `updated_at` | timestamptz | |

Steps are a template. Each execution snapshots them into its checkpoint state
so later edits do not change an in-flight run.

### 3.5 Execution state

#### `scheduled_jobs`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `automation_id` | uuid | composite FK to automations |
| `occurrence_at` | timestamptz NOT NULL | the scheduled instant (UTC) |
| `run_at` | timestamptz NOT NULL | earliest dispatch time (backoff aware) |
| `status` | text NOT NULL DEFAULT `'pending'` | see state machine |
| `attempts` | integer NOT NULL DEFAULT 0 | dispatch attempts |
| `max_attempts` | integer NOT NULL DEFAULT 5 | |
| `claimed_at`, `claim_expires_at` | timestamptz | lease |
| `locked_by` | text | worker identifier |
| `workflow_execution_id` | uuid NULL | set after dispatch |
| `idempotency_key` | text NOT NULL | `automation_id:occurrence_at` |
| `last_error` | jsonb | |
| `created_at`, `updated_at` | timestamptz | |

Indexes:

- UQ `(user_id, idempotency_key)`
- UQ `(automation_id, occurrence_at)`
- `(run_at) WHERE status = 'pending'` - the claim index
- `(claim_expires_at) WHERE status = 'claimed'` - stale-lease recovery

#### `workflow_executions`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `automation_id` | uuid | |
| `scheduled_job_id` | uuid UQ FK scheduled_jobs | one execution per job |
| `status` | text NOT NULL DEFAULT `'pending'` | see state machine |
| `state` | jsonb NOT NULL DEFAULT `'{}'` | **checkpoint**: plan, step cursor, partial results, snapshot of steps |
| `current_step_index` | integer NOT NULL DEFAULT 0 | |
| `version` | integer NOT NULL DEFAULT 0 | optimistic concurrency |
| `locked_by` | text | step worker |
| `locked_until` | timestamptz | lease |
| `cancel_requested_at` | timestamptz | cooperative cancellation |
| `last_error` | jsonb | |
| `started_at`, `finished_at` | timestamptz | |
| `created_at`, `updated_at` | timestamptz | |

Index: `(user_id, created_at DESC)`, partial `(status) WHERE status IN
('pending','running','waiting_approval','waiting_external','retrying')` for
recovery scans.

#### `task_executions`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `workflow_execution_id` | uuid FK CASCADE | |
| `step_index` | integer NOT NULL | |
| `attempt` | integer NOT NULL DEFAULT 1 | UQ `(workflow_execution_id, step_index, attempt)` |
| `status` | text NOT NULL DEFAULT `'pending'` | see state machine |
| `tool_name` | text | |
| `provider`, `model` | text | for agent steps |
| `input`, `output` | jsonb | redacted where required |
| `error` | jsonb | typed error payload |
| `idempotency_key` | text NOT NULL | UQ `(user_id, idempotency_key)` |
| `started_at`, `finished_at` | timestamptz | |
| `duration_ms` | integer | |
| `created_at` | timestamptz | |

#### `device_commands`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `device_id` | uuid FK devices | target device |
| `workflow_execution_id` | uuid NULL FK | |
| `task_execution_id` | uuid NULL FK | |
| `tool_name` | text NOT NULL | e.g. `device.alarm.create` |
| `payload` | jsonb NOT NULL | validated tool input |
| `status` | text NOT NULL DEFAULT `'pending'` | see state machine |
| `fcm_message_id` | text | |
| `expires_at` | timestamptz NOT NULL | don't fire stale alarms |
| `delivered_at`, `acked_at` | timestamptz | |
| `result`, `error` | jsonb | confirmed OS result |
| `idempotency_key` | text NOT NULL | UQ `(user_id, idempotency_key)` |
| `created_at`, `updated_at` | timestamptz | |

### 3.6 Permissions, approvals, audit

#### `tool_permissions` (implemented in M4A)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `tool_id` | text NOT NULL | registry id, e.g. `system.get_current_time` |
| `decision` | text NOT NULL | CHECK allowed/approval_required/denied |
| `constraints` | jsonb NOT NULL DEFAULT `'{}'` | reserved for scoped grants |
| `expires_at` | timestamptz | standing grants must be finite |
| `revoked_at` | timestamptz | immediate revocation, checked on every execution |
| `created_at`, `updated_at` | timestamptz | |

UQ `(user_id, tool_id)`. **A missing row denies.** The gateway evaluates the
row on every call; re-granting clears `revoked_at`.

#### `tool_execution_records` (M4A)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | execution id |
| `user_id` | uuid FK auth.users | |
| `request_id` | uuid | correlation id per gateway call |
| `tool_id`, `tool_version` | text | from the registry |
| `idempotency_key` | text NULL | UQ `(user_id, idempotency_key)` partial |
| `argument_hash` | text | SHA-256 of canonical validated arguments |
| `permission_decision` | text | allowed/approval_required/denied/not_granted |
| `approval_required` | boolean | |
| `status` | text | running/succeeded/failed/timed_out/denied/approval_required/rate_limited/ambiguous |
| `error_category` | text | normalized tool error code |
| `result`, `result_metadata` | jsonb | stored for idempotent replay; service-only |
| `started_at`, `finished_at`, `duration_ms` | | terminal rows always have `finished_at` |
| `created_at` | timestamptz | |

Service-role only (RLS enabled, no client policies, no client privileges).
Raw arguments are never stored.

#### `approval_requests`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `workflow_execution_id` | uuid FK | |
| `task_execution_id` | uuid FK | |
| `tool_name` | text NOT NULL | |
| `summary` | text NOT NULL | human-readable action description |
| `input_preview` | jsonb | redacted preview for the UI |
| `input_hash` | text NOT NULL | binds approval to exact validated input |
| `risk_level` | text NOT NULL | CHECK low/medium/high |
| `status` | text NOT NULL DEFAULT `'pending'` | pending/approved/denied/expired/consumed/canceled |
| `expires_at` | timestamptz NOT NULL | request TTL (default 24 h) |
| `decided_by` | uuid NULL FK auth.users | the human approver |
| `decided_at` | timestamptz | |
| `token_hash` | text | written when the grant is redeemed (audit) |
| `token_expires_at` | timestamptz | short-lived redemption window |
| `consumed_at` | timestamptz | atomic single-use marker |
| `consumed_by` | text | worker that redeemed the grant |
| `created_at`, `updated_at` | timestamptz | |

Partial UQ `(task_execution_id) WHERE status = 'pending'` - one open ask per
step. UQ `(token_hash) WHERE token_hash IS NOT NULL`.

Durability rules:

- The approval is a database row, so it **survives FastAPI restarts, cold
  starts and deployments**. There is no in-memory approval authority.
- `input_hash = SHA-256(JCS({user_id, task_execution_id, tool_name,
  tool_version, input}))` where JCS is RFC 8785 canonical JSON. Any change to
  the action invalidates the approval.
- `decided_by` is always the authenticated end user; agents have no route to
  decide.
- Consumption is one atomic statement, executed in the same transaction that
  claims the tool call:

```sql
update public.approval_requests
   set status      = 'consumed',
       consumed_at = now(),
       consumed_by = $5,
       token_hash  = $2
 where id = $1
   and user_id = $3
   and input_hash = $4
   and status = 'approved'
   and consumed_at is null
   and token_expires_at > now()
returning id;
-- Zero rows returned => the tool MUST NOT execute.
```

The row lock serializes concurrent redeemers: exactly one transaction gets
the row. The raw approval token is never stored, logged, or placed in LLM
context (see [security-model.md](./security-model.md)).

#### `tool_audit_logs` (append-only, implemented in M4A)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `execution_id` | uuid NULL FK tool_execution_records | survives record deletion (`SET NULL`) |
| `request_id` | uuid | |
| `tool_id`, `tool_version` | text | |
| `argument_hash` | text | never the raw arguments |
| `permission_decision` | text | |
| `approval_required` | boolean | |
| `status` | text | |
| `error_category` | text | |
| `started_at`, `finished_at`, `duration_ms` | | |
| `result_metadata` | jsonb | counts/flags only, never results |
| `created_at` | timestamptz | |

No `updated_at`: rows are never modified. Retention: default 90 days, then
purged by a cron job (configurable per deployment). Purging is performed by a
superuser-owned maintenance function, not by an application role.

Append-only is enforced by **privileges plus a guard trigger**, not by RLS
alone:

```sql
revoke all on public.tool_audit_logs from anon;
revoke insert, update, delete on public.tool_audit_logs from authenticated;
grant select on public.tool_audit_logs to authenticated;
revoke update, delete on public.tool_audit_logs from service_role;

create or replace function public.prevent_audit_mutation()
returns trigger
language plpgsql
as $$
begin
  raise exception 'tool_audit_logs is append-only';
end $$;

create trigger tool_audit_logs_no_mutation
  before update or delete on public.tool_audit_logs
  for each row execute function public.prevent_audit_mutation();
```

The privilege revoke stops ordinary roles; the trigger stops roles that
somehow retain the grant (including `service_role`). Only the table owner can
disable it, and that requires a database-owner credential that no application
holds. The isolation suite must prove that `authenticated` and `service_role`
cannot `UPDATE` or `DELETE` audit rows.

### 3.6b Workflow engine tables (M4B)

Implemented by `20261218090001_workflow_engine.sql`. All are user-owned
(`user_id` on every row), UUID-keyed, UTC-timestamped and RLS-protected with
client SELECT-only policies; writes are service-role only.

| Table | Purpose | Key constraints |
|---|---|---|
| `workflows` | Validated plan + lifecycle status | `UQ (id, user_id)`, status CHECK, plan jsonb |
| `workflow_steps` | One validated tool call per step | `UQ (workflow_id, sequence_number)`, composite FK to `workflows`, sequence 1-8, canonical `argument_hash`, `depends_on int[]` |
| `workflow_executions` | Durable run with a fenced lease | one active run per workflow (partial unique), lease triple check, checkpoint/failure/retry columns |
| `step_executions` | One attempt: fencing token, lease, tool link | `UQ (workflow_step_id, attempt_number)`, `UQ (user_id, idempotency_key)`, FK to `tool_execution_records` |
| `approval_requests` | Human approval bound to one exact action | one pending per step (partial unique), `argument_hash`, `expires_at`, `decided_by`, `consumed_at` |

Indexes support claims (`lease_expires_at` partial), retry scans
(`workflow_steps (status, next_retry_at)`), per-user history and approval
lookups. No credentials are stored; arguments are stored only because durable
re-execution requires them, and they never reach audit logs.

### 3.7b Scheduling, notifications and device commands (M4C)

Implemented by `20261219090001_automations.sql` and
`20261219090002_notifications_commands_replay.sql`. All tables are user-owned,
UUID-keyed, UTC-timestamped, RLS-protected (client SELECT where useful) and
writes are service-role only with explicit ownership in repositories.

| Table | Purpose | Key constraints |
|---|---|---|
| `automations` | Schedule bound to a workflow | composite FK to `workflows`, status/misfire CHECK, `next_run_at`/`last_run_at`, IANA `timezone` |
| `scheduled_occurrences` | One intended run per UTC instant | `UQ (automation_id, occurrence_at)`, `UQ (user_id, idempotency_key)`, partial claim index |
| `notifications` | Durable in-app events | type CHECK (incl. `system_alert`), read_at, partial unread index, RLS select own |
| `notification_events` | Event de-duplication | `PK (event_key, user_id)`, no client privileges |
| `notification_deliveries` | Per-device FCM outbox (M9) | `UQ (notification_id, device_id)`, composite FK to `devices`, status CHECK, attempts/backoff/lease, service-only |
| `notification_preferences` | Per-user push categories (M9) | `user_id` PK, category booleans, owner-only RLS select, service-only writes |
| `device_commands` | Cloud-side device action contract | composite FK to `devices`, status CHECK, idempotency UQ, expiry, ack must include result or error |
| `dispatch_replays` | Nonce replay protection | nonce PK, expiry index, cleanup function |

`devices` gained `UQ (id, user_id)` to support the composite FK. No audit or
approval table was weakened. Retention periods: notifications 90 d (read
only), device commands 30 d (terminal), occurrences 90 d (`skipped` only),
dispatch nonces per `DISPATCH_REPLAY_TTL_SECONDS`. Delivery rows cascade with
their notification and device.

M9 push semantics: a `sent` delivery only means FCM accepted the message; it
never sets `notifications.read_at`. `failed` is the dead-letter state;
`skipped` means the user disabled that category after the row was queued. FCM
registration tokens live only in `devices.fcm_token` (unique partial index),
never in delivery rows or API responses.

### 3.7 Notifications, integrations, provider usage

#### `notifications`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `kind` | text NOT NULL | approval_needed/execution_result/device_action/system |
| `title`, `body` | text NOT NULL | |
| `data` | jsonb | deep-link payload, ids |
| `status` | text NOT NULL DEFAULT `'pending'` | CHECK pending/sent/failed |
| `fcm_message_id` | text | |
| `related_execution_id` | uuid NULL | |
| `read_at` | timestamptz | |
| `created_at` | timestamptz | |

#### `integrations`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | |
| `provider` | text NOT NULL | e.g. google_calendar |
| `external_account_id` | text | |
| `scopes` | text[] | granted OAuth scopes |
| `status` | text NOT NULL DEFAULT `'active'` | CHECK active/revoked/error |
| `metadata` | jsonb NOT NULL DEFAULT `'{}'` | non-secret account info |
| `created_at`, `updated_at` | timestamptz | |

UQ `(user_id, provider, external_account_id)`.

#### `integration_credentials` (service-only)

| Column | Type | Notes |
|---|---|---|
| `integration_id` | uuid PK FK integrations CASCADE | |
| `user_id` | uuid FK auth.users | composite owner check |
| `access_token_enc`, `refresh_token_enc` | bytea | AES-256-GCM, key server-only |
| `token_expires_at` | timestamptz | refresh before use |
| `scopes`, `token_type` | text | granted scopes |
| `created_at`, `updated_at` | timestamptz | |

RLS enabled with **no policies**: no client can read or write it. Only the
service role (backend) decrypts tokens at use time. `INTEGRATION_TOKEN_KEY` is
server-only; tokens are never logged or returned.

#### `integration_oauth_states` (service-only)

| Column | Type | Notes |
|---|---|---|
| `state_hash` | text PK | SHA-256 of the random state |
| `user_id` | uuid FK auth.users | who started the flow |
| `provider`, `scopes` | text | |
| `expires_at`, `consumed_at` | timestamptz | single-use, short TTL |

The browser callback carries no JWT; the hashed, single-use state row is the
only link to the authenticated user who started the flow.

#### `plan_drafts` (M11)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK auth.users | owner from JWT |
| `request` | text NOT NULL | original instruction, 3-2000 chars |
| `status` | text NOT NULL | needs_clarification/ready/executed/discarded |
| `plan` | jsonb NOT NULL | validated `WorkflowPlanResponse` |
| `questions`, `answers` | jsonb arrays | clarification round-trip |
| `workflow_id` | uuid FK workflows SET NULL | attached once, atomically |
| `created_at`, `updated_at` | timestamptz | |

RLS: owner-only select; no client write policy (FastAPI owns writes). Drafts are the durable boundary between the LLM proposal and explicit execution.

#### `proactive_preferences` / `proactive_suggestions` (M12)

| Table | Purpose | Key constraints |
|---|---|---|
| `proactive_preferences` | Per-user switches, quiet hours, daily cap, `last_run_at` | owner PK, max_per_day CHECK, owner-only RLS select, service writes |
| `proactive_suggestions` | Grounded suggestions with reasons | `UQ (user_id, dedupe_key)`, category/status CHECK, owner-only RLS select, service writes |

Suggestions reference at most one workflow, approval or memory (`on delete set
null`) and are never an execution record. Quiet hours are evaluated in the
profile timezone; a notification is only created when preferences, quiet hours
and the daily cap allow it. Dismissal is user-scoped.

#### `agent_runs` / `agent_steps` (M13)

| Table | Purpose | Key constraints |
|---|---|---|
| `agent_runs` | Durable bounded agent graph with checkpoint, budget and fenced lease | `UQ (id, user_id)`, status CHECK, calls/tokens bounds, owner-only RLS select, service writes |
| `agent_steps` | One LLM call per step with typed output and tool results | `UQ (run_id, sequence)`, composite owner FK to `agent_runs`, role/status CHECK, owner-only RLS select |

The graph is stored server-side; agent output cannot modify it. Tool results record only allowlisted, gateway-mediated calls. A `sent`/`succeeded` step is not proof that a tool action happened outside the gateway audit trail.

#### `projects`, `project_milestones`, `project_tasks`, `project_events` (M14)

| Table | Purpose | Key constraints |
|---|---|---|
| `projects` | Durable project with goal, constraints, criteria, lease and checkpoint | `UQ (id, user_id)`, status CHECK, owner-only RLS select, service writes |
| `project_milestones` | Ordered milestones per project | `UQ (id, project_id)`, `UQ (project_id, sequence)`, composite owner FK |
| `project_tasks` | Persistent task graph (`manual`/`agent`) | status CHECK, dependency UUID array validated in the service, optional agent run/workflow, approval flag |
| `project_events` | Append-only project memory and execution history | kind/actor CHECK, composite owner FK, owner-only RLS select |

Completion is never inferred: the project becomes `completed` only through the
authenticated `verify` action after every task is terminal and written criteria
exist. Tasks and history are retained after cancellation.

#### `provider_usage`
| Column | Type | Notes |
|---|---|---|
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid NULL FK auth.users | NULL for system tasks |
| `provider`, `model` | text NOT NULL | |
| `task_class` | text | reasoning/extraction/summary/embedding |
| `tokens_in`, `tokens_out` | integer | |
| `latency_ms` | integer | |
| `status` | text NOT NULL | CHECK succeeded/failed/rate_limited |
| `error_code` | text | |
| `created_at` | timestamptz | |

Used for quotas, cost visibility and provider health. Index
`(provider, created_at)`, `(user_id, created_at)`.

## 4. Row Level Security strategy

### 4.1 Rules

1. `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` on **every** table in
   `public` (integration_credentials intentionally has no policies).
2. Policies are per-operation and explicit. No table relies on "no policy =
   allowed".
3. The `authenticated` role can normally only `SELECT` its own rows. Writes
   that matter go through FastAPI using the service role, which is itself
   audited.
4. The `anon` role has no access to user tables (only `profiles` fields
   explicitly made public, if any - currently none).
5. `service_role` bypasses RLS by design. **RLS therefore protects nothing for
   service-role queries**: every backend query must scope by the `user_id`
   taken from the verified JWT, and ownership checks are mandatory server
   code. The service role is never present on Android and is used only inside
   trusted server processes.
6. Storage buckets (if used) are private, with object paths prefixed by
   `user_id` and policies matching the JWT.

### 4.2 Ownership predicate

```sql
-- Stable helper; Supabase's auth.uid() reads the JWT claim.
create or replace function public.is_owner(row_user_id uuid)
returns boolean
language sql
stable
as $$ select (select auth.uid()) = row_user_id $$;
```

Policies use `is_owner(user_id)`. Wrapping `auth.uid()` in a subselect lets
Postgres evaluate it once per statement rather than per row.

### 4.3 Example policies

```sql
alter table public.memories enable row level security;

create policy memories_select_own
  on public.memories for select
  to authenticated
  using (public.is_owner(user_id) and deleted_at is null);

-- Deliberately no INSERT/UPDATE/DELETE policies for clients:
-- memory writes and deletions go through FastAPI (service role), which
-- enforces ownership, policy and audit itself. RLS remains the backstop.
```

```sql
-- Execution internals: read-only for the client.
alter table public.workflow_executions enable row level security;

create policy workflow_executions_select_own
  on public.workflow_executions for select
  to authenticated
  using (public.is_owner(user_id));

-- No insert/update/delete policies: service role only.
```

```sql
-- Audit trail: users can read their own history, nobody can rewrite it.
alter table public.tool_audit_logs enable row level security;

create policy tool_audit_logs_select_own
  on public.tool_audit_logs for select
  to authenticated
  using (public.is_owner(user_id));

-- Deliberately no update/delete policies for any client role.
```

### 4.4 Client access matrix

| Table | Client SELECT | Client writes | Notes |
|---|---|---|---|
| profiles | own | own (limited columns via API) | timezone/preferences editable |
| devices | own | own (register/deactivate via API) | FCM token never logged |
| conversations | own | own (create/archive via API) | |
| messages | own | insert as `user` via API | assistant rows are server-written |
| memories | own (not deleted) | via API only | deletion is controlled |
| automations | own | via API only | enabling/pausing validated |
| automation_steps | own | via API only | |
| scheduled_jobs | own | none | service-managed |
| workflow_executions | own | none | service-managed |
| task_executions | own | none | service-managed |
| device_commands | own | ack via API only | result must come from device |
| tool_permissions | own | via API only | user-facing consent; missing = deny |
| tool_execution_records | **none** | none | service role only |
| approval_requests | own | decision via API only | never direct status update |
| tool_audit_logs | own | none | append-only (privileges + trigger) |
| notifications | own | mark read via API | |
| integrations | own | OAuth flow / revoke via API | |
| integration_credentials | **none** | none | service role only |
| provider_usage | none (aggregate view later) | none | service role only in M3 |

### 4.5 RLS verification

RLS is only trustworthy when tested. Milestone M1 adds an automated test suite
(SQL or pgTAP) that, for each table, checks:

- user A cannot select/insert/update/delete user B's rows;
- `anon` gets nothing;
- service role can perform the operations the backend needs;
- policy-protected columns cannot be smuggled through PostgREST filters or
  `returning` clauses.

## 5. Functions and triggers

| Object | Type | Purpose |
|---|---|---|
| `set_updated_at()` | trigger fn | Maintain `updated_at` on mutable tables |
| `handle_new_user()` | trigger fn on `auth.users` | Create a profile row |
| `claim_due_jobs(batch_size, worker_id)` | SQL fn, service-only | Atomically lease due jobs (`FOR UPDATE SKIP LOCKED`) |
| `requeue_expired_claims()` | SQL fn, service-only | Recover crashed workers with backoff |
| `materialize_next_occurrence(automation_id)` | SQL fn, service-only | Create the next job from an RRULE |
| `purge_deleted_memories()` | SQL fn, cron | Hard-delete after the retention window |
| `purge_expired_artifacts()` | SQL fn, cron | Expire device commands, old notifications, audit retention |
| `ensure_execution(job_id)` | SQL fn, service-only | Idempotently create/link the workflow execution for a claimed job |
| `scheduler-tick` | Edge Function, cron via `pg_net` | Claims due jobs then dispatches bounded steps |

`EXECUTE` on service-only functions is revoked from `authenticated` and
`anon`; they run with the definer's privileges and validate inputs.

## 6. Idempotency and recovery metadata

Every externally visible action has a deterministic idempotency key:

- scheduled job: `automation_id:occurrence_at` (UTC ISO-8601)
- workflow execution: `job:<scheduled_job_id>`
- task execution: `<workflow_execution_id>:<step_index>:<attempt>` - the
  attempt suffix is for the audit trail; the *effect* key is
  `<workflow_execution_id>:<step_index>` so retries of the same step share one
  effect identity.
- tool call: supplied by the execution engine and recorded uniquely in
  `tool_audit_logs (user_id, idempotency_key)`.

Retry/recovery columns: `attempts`, `max_attempts`, `run_at` (backoff),
`claimed_at`, `claim_expires_at`, `locked_by`, `last_error`, plus status.

Honest limitation: BLITZ guarantees **at-least-once step delivery** and
**at-most-once external effect where the provider supports idempotency keys**.
Tools without provider-side idempotency are never retried blindly after an
ambiguous failure - the execution pauses and the user decides. This is
enforced in the tool gateway (see [execution-engine.md](./execution-engine.md)).

## 7. Timezone handling

- All instants stored as `timestamptz` (UTC).
- `profiles.timezone` and `automations.timezone` store IANA names.
- Recurrence is expanded in the automation's timezone, then converted to UTC
  for `occurrence_at`.
- DST rules: a nonexistent local time (spring forward) shifts to the first
  valid instant after the gap; an ambiguous local time (fall back) resolves
  to the earlier UTC instant. Occurrence uniqueness is on UTC timestamps.
- Devices report their own timezone; the user's profile timezone wins for
  scheduling unless the automation overrides it.

## 8. Deletion, retention and privacy

| Data | Retention |
|---|---|
| Conversations/messages | Until the user deletes them |
| Memories | Soft-deleted immediately, purged after 30 days |
| Task/workflow execution state | 90 days after terminal state, then summarized/purged |
| Tool audit logs | 90 days by default (security review may extend) |
| Notifications | 30 days |
| Provider usage | 180 days aggregated |
| Device commands | 30 days |

User account deletion cascades through `auth.users` foreign keys. A
pre-deletion export is offered by the API. Audit tombstones may remain
without personal content where required for security review.

Backups: free-tier Supabase does not provide point-in-time recovery; the
roadmap treats scheduled logical exports as a development-stage mitigation,
not a production backup strategy.

## 9. Migration strategy

- All schema changes live in `supabase/migrations/NNNN_description.sql`.
- Forward-only. Destructive changes require a two-step migration
  (add new → backfill → drop old in a later release).
- Every migration that touches a user table must update or verify its RLS
  policies and the RLS test suite in the same change.
- `supabase db reset` must reproduce the schema locally from migrations alone.
- Seeding is limited to reference data; no fake users or fake agent activity.
