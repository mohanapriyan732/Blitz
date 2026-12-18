# BLITZ Execution Engine

Status: Phase 0 design.
Related: [Database design](./database-design.md) ·
[Agent specifications](./agent-specifications.md) · [Architecture](./architecture.md)

---

## 1. Goals and invariants

The engine runs autonomous work safely on unreliable, free-tier infrastructure.

Invariants:

1. **Durable state only.** Schedules, leases, checkpoints and results live in
   PostgreSQL. No in-memory timer is authoritative.
2. **Bounded steps.** One invocation executes a bounded amount of work
   (default: one workflow step, chained at most 3 times) and exits.
3. **At-least-once delivery, at-most-once effect where supported.** Every step
   has an idempotency key; ambiguous non-idempotent failures pause for a human.
4. **Leases, not locks forever.** A crashed worker's claim expires and the job
   is recovered.
5. **Checkpoint after every step.** A restart resumes from the last committed
   step, never from the beginning.
6. **Cancellation and pause always win** at step boundaries.
7. **No false success.** A step is `succeeded` only with a confirmed result;
   device actions require an Android acknowledgement.
8. **UTC storage, IANA timezone semantics** for recurrence.

## 2. State machines

Canonical statuses (mirrored by DB `CHECK` constraints).

### 2.1 `scheduled_jobs` (trigger occurrence)

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> claimed: claim_due_jobs
    claimed --> dispatched: execution created
    claimed --> pending: lease expired (backoff)
    pending --> paused: automation paused
    paused --> pending: resume
    pending --> canceled: user cancels
    paused --> canceled
    dispatched --> completed: workflow succeeded
    dispatched --> failed: workflow failed / denied
    dispatched --> pending: dispatch failed before start (backoff)
    failed --> dead_letter: attempts exhausted
    completed --> [*]
    canceled --> [*]
    dead_letter --> [*]
```

### 2.2 `workflow_executions`

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running: first step claimed
    running --> waiting_approval: T2 approval requested
    waiting_approval --> running: approved
    waiting_approval --> failed: denied / expired
    running --> waiting_external: device command issued
    waiting_external --> running: device acked
    waiting_external --> failed: command expired
    running --> retrying: transient error
    retrying --> running: backoff elapsed
    running --> paused: user pause
    paused --> running: resume
    running --> succeeded: all steps done
    running --> failed: permanent error / max attempts
    running --> canceled: user cancel
    waiting_approval --> canceled
    waiting_external --> canceled
    succeeded --> [*]
    failed --> [*]
    canceled --> [*]
```

### 2.3 `task_executions` (one attempt of one step)

`pending → running → succeeded | failed | timed_out | canceled | skipped`.
Each retry inserts a **new row** with `attempt + 1`; rows are immutable after
finish.

### 2.4 `device_commands`

`pending → delivered → acked → succeeded | failed`, with
`pending|delivered → expired`, `pending → canceled`.

### 2.5 `approval_requests`

`pending → approved → consumed` or `pending → denied | expired | canceled`.

Terminal statuses: `succeeded`, `failed`, `canceled`, `completed`, `denied`,
`expired`, `dead_letter`.

## 3. Scheduler tick

Every minute, Supabase Cron (pg_cron) invokes `scheduler-tick` through
`pg_net`. The shared secret is read from Supabase Vault, never hard-coded in
the cron command.

```mermaid
sequenceDiagram
    participant CRON as pg_cron
    participant NET as pg_net
    participant EF as Edge Function scheduler-tick
    participant DB as PostgreSQL
    participant API as FastAPI

    CRON->>NET: POST scheduler-tick (secret from Vault)
    NET->>EF: HTTP request
    EF->>DB: rpc claim_due_jobs(batch=10, worker=ef-...)
    DB-->>EF: claimed job ids (leases set)
    loop bounded concurrency (<=5)
        EF->>DB: rpc ensure_execution(job_id)
        DB-->>EF: execution_id
        EF->>API: POST /internal/execute-step (signed, execution_id)
        API-->>EF: step outcome (or timeout)
    end
    EF-->>NET: 200 summary
    NET->>DB: response stored (observability only)
```

### 3.1 Atomic claim

```sql
-- service_role only; SECURITY DEFINER
create or replace function public.claim_due_jobs(
  p_batch integer default 10,
  p_worker text default 'scheduler'
) returns setof public.scheduled_jobs
language plpgsql
as $$
begin
  return query
  with due as (
    select id
    from public.scheduled_jobs
    where status = 'pending'
      and run_at <= now()
      and exists (
        select 1 from public.automations a
        where a.id = automation_id and a.enabled
      )
    order by run_at
    for update skip locked
    limit p_batch
  )
  update public.scheduled_jobs j
     set status        = 'claimed',
         claimed_at    = now(),
         claim_expires_at = now() + interval '5 minutes',
         locked_by     = p_worker
    from due
   where j.id = due.id
  returning j.*;
end;
$$;
```

`FOR UPDATE SKIP LOCKED` makes concurrent ticks safe: no job is claimed twice.

### 3.2 Execution creation

`ensure_execution(job_id)` is transactional and idempotent:

- insert `workflow_executions` with `scheduled_job_id = job_id` (unique) and
  `state = {steps snapshot, goal, ...}`;
- set the job to `dispatched` and link `workflow_execution_id`;
- if a row already exists, return it (replay safe).

### 3.3 Dispatch

The Edge Function calls FastAPI with an HMAC-signed request containing
`execution_id`, `job_id`, timestamp and nonce. If FastAPI is cold, sleeping or
erroring, the call fails; the job lease expires and recovery requeues it with
backoff. Work is delayed, not lost.

## 4. Step execution lifecycle

`POST /internal/execute-step` (FastAPI):

1. **Load and lease** the execution with `SELECT ... FOR UPDATE`. Verify
   status is runnable, the lease is valid (or take it), and
   `cancel_requested_at` is null.
2. **Resolve the step** from the snapshotted step list at
   `current_step_index`. If the step needs another attempt, load/create the
   `task_executions` attempt row with its idempotency key.
3. **Execute** with a hard timeout (`timeout_seconds` on the step, capped by
   configuration):
   - deterministic steps: tool call through the gateway;
   - agent steps: invoke the LangGraph subgraph with a run budget;
   - approval gates: create the approval request and stop.
4. **Persist** the step result and checkpoint (`state`, `current_step_index`,
   `version = version + 1`) in the same transaction as the task row update.
5. **Decide the next action**:
   - more steps → set runnable and chain dispatch (max 3) or set a pending
     job for the next tick;
   - waiting approval/external → set the status, release the lease, notify;
   - terminal → finalize execution and job, materialize the next recurring
     occurrence, notify.

### Lease, heartbeat and cold-start recovery

| Lease | Value | Rationale |
|---|---|---|
| Job dispatch lease | 5 min | Covers a 60 s cold start plus dispatch; renewed if still pending |
| Execution lease | `min(step_timeout + 120 s, 15 min)` | One bounded step plus checkpoint write |
| Approval / device wait | no lease held | Execution is parked; resume re-acquires the lease |
| Recovery scan | every minute | Requeues expired claims |

- The job lease and the execution lease are independent. A slow step cannot
  let the job be claimed twice: `ensure_execution` is idempotent and the
  execution row is the real work lock.
- The worker extends `locked_until` when it acquires the execution (after a
  cold start), before each tool call and after long provider calls. A step
  that cannot heartbeat before its lease expires is treated as timed out.
- **A sleeping or unavailable FastAPI cannot strand work.** If it never wakes,
  the job lease expires and the job is requeued with backoff. If it wakes
  late, the execution lease may have expired; recovery marks the attempt
  `timed_out` and requeues it.
- **Bounded duplicate window.** Two workers can briefly overlap after lease
  expiry. The effect idempotency key (`<execution_id>:<step_index>`) is claimed
  in `tool_audit_logs` before the tool runs: the second worker receives the
  stored result, waits on `in_progress`, or pauses for a human if the outcome
  is unknown and the tool is not idempotent. Both attempts remain visible in
  `task_executions`; no blind double side effect is possible for idempotent
  tools.
- **Idempotency survives restarts** because keys derive only from durable ids
  (automation, occurrence, execution, step index), never from process memory
  or random values.
- Recovery is bounded: expired lease → attempt `timed_out` → `retrying` with
  backoff if attempts remain, otherwise the execution `failed` → job
  `dead_letter` → user notified. Nothing is requeued forever.

## 5. Recurrence, timezones and DST

- `automations.recurrence` is an iCalendar RRULE; `automations.timezone` is an
  IANA zone.
- The scheduler expands the next occurrence in that zone with `zoneinfo`
  (Python) or `rrule` semantics, converts to UTC, and writes
  `scheduled_jobs.occurrence_at`.
- **Invariant:** at most one non-terminal job per automation (partial unique
  index). The next occurrence is materialized when the current job reaches a
  terminal state - this prevents runaway queue growth if a workflow is slow.
- **DST policy:**
  - Spring-forward nonexistent local time → first valid instant after the gap.
  - Fall-back ambiguous local time → the earlier UTC instant, chosen once.
  - Occurrence identity is `(automation_id, occurrence_at UTC)`, so a DST
    shift can never create a duplicate execution.
- Changing an automation's recurrence/timezone cancels the pending occurrence
  and materializes the next one under the new rule (with user confirmation in
  the UI).
- Missed occurrences (scheduler down, project paused) are not backfilled by
  default. A `catch_up` policy can run the latest missed occurrence once, but
  never a burst of old runs (configurable, default off).

## 6. Retry policy

Error classification is deterministic and shared by API, agents and gateway:

| Class | Examples | Action |
|---|---|---|
| `transient` | provider 429/5xx, network timeout, DB serialization failure, host cold start | Retry with exponential backoff |
| `permanent` | invalid tool input, unknown tool, permission denied, approval denied, schema violation | Fail the step; no retry |
| `ambiguous` | Timeout after a side-effecting call whose outcome is unknown | If idempotent: retry with the same key. If not: pause and ask the user |
| `resource` | Quota exhausted, budget exceeded | Stop; notify with a retry hint |

Backoff:

```
delay = min(cap, base * 2^(attempt-1)) * random(0.5 .. 1.0)   # full jitter
base = 5s (steps) / 1m (dispatch)
cap  = 15m
```

Defaults: step attempts 3, job dispatch attempts 5, workflow step retries
count against the automation's `retry_policy`. After exhaustion the job becomes
`dead_letter`, the execution `failed`, and the user is notified with the
reason - never silently.

Retries of the same step reuse the **effect idempotency key**
`<workflow_execution_id>:<step_index>`; only the attempt row differs.

## 7. Idempotency

| Layer | Key | Replay behavior |
|---|---|---|
| Job | `automation_id:occurrence_at` | Unique index prevents duplicate occurrences |
| Execution | `job:<scheduled_job_id>` | `ensure_execution` returns the existing row |
| Step effect | `<execution_id>:<step_index>` | Tool gateway returns stored result |
| Tool call | gateway-supplied | Unique `(user_id, idempotency_key)` in audit |

The gateway claims the key before executing. If a prior row is `succeeded`,
the stored result is returned. If it is `in_progress` and stale, the outcome
is *unknown*: idempotent tools retry with the same key; others pause.

External APIs are consulted honestly: if the provider supports an idempotency
key, BLITZ passes it. If not, the tool is marked `none` and is not retried
blindly.

## 8. Approval waits

- A step requiring approval creates `approval_requests` (one open per task
  execution) and sets the execution to `waiting_approval`.
- The user decides in the app; the API validates ownership and status.
- Approval TTL: 24 h by default (configurable per automation). On expiry the
  request becomes `expired`, the step fails permanently, and the workflow
  reports it.
- On approval, the execution is made runnable and the next dispatch redeems
  the grant exactly once (see [security-model.md](./security-model.md)).
- Denial is terminal for that workflow unless the automation defines an
  explicit on-denial branch (v1: terminal).

## 9. Device waits

- A device step writes `device_commands`, sends an FCM data message, and sets
  the execution to `waiting_external` with the command `expires_at`.
- Android executes and calls `POST /v1/device-commands/{id}/ack` with a result.
  The API validates ownership and status, stores the result and makes the
  execution runnable.
- Expiry (default 10 min for alarms/reminders, configurable) fails the step
  with `DEVICE_UNREACHABLE`; the user is notified.
- Duplicate FCM deliveries are harmless: Android deduplicates by command id
  and repeats the same ack.

## 10. Cancellation and pausing

- `cancel_requested_at` on the execution is checked at every step boundary
  and before each tool call. A running tool receives a cancellation token and
  its timeout bounds the wait.
- Cancellation marks the job `canceled`, the execution `canceled`, and the
  automation's next occurrence is *not* materialized if the automation was
  disabled.
- Pause (`automation.enabled = false`) stops new claims immediately. Running
  executions finish their current step, then hold in `paused` until resumed or
  canceled. A paused automation's pending job stays `paused`.
- A user cancel is always honored over retries.

## 11. Notifications

Emitted through `notifications` + FCM (data messages only, no sensitive
bodies in the payload):

| Event | Default |
|---|---|
| Approval needed | always |
| Workflow succeeded | per automation policy (default: yes for autonomous runs) |
| Workflow failed / denied / expired | always |
| Device action result | on failure; on success if user-visible |
| Dead-lettered | always |

Deep links open the relevant task/approval screen. FCM delivery failure is
recorded; the in-app notification row remains.

## 12. Observability

Structured logs: `request_id`, `execution_id`, `job_id`, `step_index`,
`attempt`, `tool`, `outcome`, `duration_ms`. No prompt text or secrets.

Counters/metrics (derived from tables and logs):

- queue depth (`scheduled_jobs` pending), oldest pending age;
- claimed / dispatched / completed / failed / dead-lettered per hour;
- step latency and retry rate per tool;
- approval wait time and expiry rate;
- device command ack latency and expiry rate;
- provider usage, rate-limit counts, fallback counts;
- stale-lease recoveries.

## 13. Failure scenarios

| Scenario | Result |
|---|---|
| Free web host is asleep | Dispatch fails; job lease expires; retried with backoff; no loss |
| Edge Function invocation times out | Same as above; the API step may still finish and checkpoint |
| API crashes mid-step | Lease expires; recovery marks the attempt timed_out; retry if idempotent, else pause |
| API wakes after its lease expired | Recovery has already requeued; the idempotency key prevents a duplicate effect; both attempts are recorded |
| DB connection drops | Transaction rolls back; no partial checkpoint |
| Duplicate FCM delivery | Android dedupes by command id and re-acks |
| Device offline | Command expires; workflow reports failure; local alarms unaffected |
| Approval never answered | Request expires; workflow fails with a clear notification |
| Provider rate limit | Provider fallback; if both fail, retry with backoff |
| Two scheduler ticks race | `FOR UPDATE SKIP LOCKED` claims each job once |
| DST transition | Occurrence computed in user's zone; UTC uniqueness prevents duplicates |
| User cancels while step runs | Step times out or completes; cancellation applied at the next boundary |
| Project paused (free tier inactivity) | Queue waits; on resume jobs run late and are recorded as late, not backfilled by default |

## 14. Limits (defaults, configurable)

| Limit | Default |
|---|---|
| Steps per workflow | 8 |
| Steps chained per invocation | 3 |
| Step timeout | 120 s (agent), 30 s (tool), 10 min (device wait) |
| Job dispatch attempts | 5 |
| Step attempts | 3 |
| Job dispatch lease | 5 min |
| Execution lease | min(step timeout + 2 min, 15 min) |
| Concurrent executions per user | 2 |
| Concurrent step dispatches globally | 5 |
| Approval TTL | 24 h |
| Workflow wall-clock deadline | 24 h (then dead-letter with explanation) |

These limits protect the free tier and the user from runaway work. They are
enforced in code and reflected in the database's retry columns.

## 15. M4B implementation (durable workflow engine)

Implemented in `cloud/api/app/workflows`, backed by five tables: `workflows`,
`workflow_steps`, `workflow_executions`, `step_executions`,
`approval_requests`.

### State machines

| Entity | States |
|---|---|
| Workflow | draft, pending_approval, ready, running, paused, completed, failed, cancelled |
| Workflow execution | pending, running, waiting_approval, paused, completed, failed, cancelled |
| Workflow step | pending, ready, running, waiting_approval, completed, failed, retry_wait, cancelled |
| Step attempt | running, completed, failed, cancelled |
| Approval | pending, approved, denied, expired, consumed, cancelled |

Transitions live in `app/workflows/state.py` and are enforced in services;
SQL updates also carry `WHERE status = ...` predicates so a racing update
cannot apply an invalid transition.

### Claim and lease

`claim_next()` atomically selects one runnable execution with an eligible step
and leases it:

```sql
with candidate as (
  select we.id from public.workflow_executions we
  where we.status in ('pending','running')
    and (we.lease_expires_at is null or we.lease_expires_at < now())
    and exists (select 1 from public.workflow_steps ws
                where ws.workflow_id = we.workflow_id
                  and ws.status in ('ready','retry_wait')
                  and (ws.next_retry_at is null or ws.next_retry_at <= now()))
  order by we.created_at
  for update skip locked
  limit 1
)
update public.workflow_executions we
   set status='running', lease_owner=$1, lease_token=gen_random_uuid(),
       lease_expires_at=now() + $2 * interval '1 second', claimed_at=now()
  from candidate where we.id = candidate.id
returning we.*;
```

The worker then creates one `step_executions` attempt (with its own fencing
`lease_token`) and extends the execution lease to cover the tool timeout plus
overhead. **One tick executes at most one bounded step.**

### Completion fencing

Attempt completion and lease clearing use `WHERE id = $1 AND lease_token = $2
AND status = 'running'`. A stale worker whose lease expired affects 0 rows and
its result is discarded - it can never overwrite a newer worker's state.

### Retry

Transient, rate-limit, timeout and resource failures retry with exponential
backoff (base 2 s, cap 300 s, ±20 % jitter) while attempts remain and the tool
is not `idempotency=none`. Ambiguous outcomes never retry blindly. Permanent,
permission and authentication failures fail the step and the workflow.
`next_retry_at` is persisted on the step.

### Recovery

`recover_expired_leases()` locks expired attempts with `FOR UPDATE SKIP
LOCKED` and reconciles them against the M4A tool execution record that shares
the attempt's idempotency key:

| Tool record | Action |
|---|---|
| none | Tool never ran: retry if attempts remain, else fail |
| succeeded | Adopt the result, complete the step, settle the workflow |
| running | Ambiguous: fail the step (no blind retry) |
| failed, retryable, idempotent tool | Schedule retry |
| failed, permanent | Fail step and workflow |

An execution lease is cleared only when it is actually expired, so a newer
worker's lease is never removed.

### Approvals

Approval requests bind `(user_id, workflow_id, step_id, tool_id, tool_version,
argument_hash, expires_at)` and are single-use. The worker creates one when a
sensitive step becomes eligible. A human decides through `/v1/approvals`; the
LLM has no route. The **gateway** consumes the approval atomically
(`UPDATE ... WHERE status='approved' AND consumed_at IS NULL AND expires_at >
now() AND argument_hash = ...`), so changed arguments or a reused grant cannot
execute. Denial or expiry fails the step and the workflow.

### Worker interface

`POST /internal/worker/tick` (shared worker secret, never a user JWT) performs
recovery plus at most one step and returns what happened. M4C can invoke it
from Supabase Cron or an Edge Function; no always-running process is required.

### M4B limitations

- A denied or expired approval fails the whole workflow; there is no
  on-denial branch.
- Cancellation is cooperative: a step already executing finishes and is
  recorded.
- `workflow_steps.arguments` are stored (required for durable re-execution) in
  a service-only, user-scoped table and are never written to audit logs.
- The worker runs in-process when invoked; scheduling/dispatch is M4C.
- No approval push/in-app notifications yet (M4C).
- `depends_on` uses sequence numbers validated by the planner rather than a
  normalized dependency table.
