## 15. M4C implementation (scheduling and cloud automation)

M4C adds durable schedules and secure dispatch on top of the M4B worker. The
worker itself is unchanged in substance: it still executes at most one bounded
step per invocation. Scheduling only *creates* work.

### Tables

`automations` (validated schedule, IANA timezone, `next_run_at`/`last_run_at`,
status, misfire policy, bounded `max_catch_up`), `scheduled_occurrences` (one
row per intended UTC instant, unique `(automation_id, occurrence_at)` plus a
unique per-user idempotency key), `notifications`, `device_commands`,
`notification_events` (event de-duplication) and `dispatch_replays` (nonce
replay protection, with a cleanup function).

### DST and misfire policy

- Schedule format is a restricted JSON object (`freq` ∈ once/daily/weekly/
  monthly, `interval`, local `hour`/`minute`, `byweekday`, `bymonthday`,
  `scheduled_at` for once). Arbitrary RRULE strings are rejected.
- Nonexistent local time (spring forward) shifts to the first valid instant
  after the gap. Ambiguous local time (fall back) resolves to the earlier
  (fold=0) instant.
- Changing an automation's timezone recomputes `next_run_at` from the same
  local time in the new zone.
- Missed runs: `skip` (default, advance to the next future occurrence),
  `coalesce` (one occurrence at "now"), `catch_up` (at most `max_catch_up`,
  default 3, max 10). Anything beyond the cap is skipped, never run in a
  burst.

### Claim and dispatch

`SchedulerService.dispatch()`:

1. expire stale occurrence claims;
2. claim due automations with `FOR UPDATE SKIP LOCKED`, bounded by
   `DISPATCH_BATCH_SIZE`;
3. per automation, compute occurrences under the misfire policy inside a
   transaction: insert the occurrence, clone the workflow definition, create
   an M4B workflow execution, attach the execution id, advance `next_run_at`;
4. emit notifications for executed/skipped/failed automations.

The unique `(automation_id, occurrence_at)` constraint plus the per-user
idempotency key mean repeated or concurrent ticks cannot create duplicate
workflows. Paused/cancelled/expired/ended automations are never claimed.

### Secure dispatch protocol

`POST /internal/dispatch/tick`, `/internal/worker/tick`,
`/internal/ops/metrics` (GET), `/internal/retention/run` (POST) require:

```
X-Dispatch-Timestamp: unix seconds
X-Dispatch-Nonce: unique string
X-Dispatch-Body-Digest: sha256(canonical_body)
X-Dispatch-Signature: hex hmac_sha256(secret,
    "METHOD\nPATH\nTIMESTAMP\nNONCE\nDIGEST")
```

Canonical body is JSON with sorted keys and compact separators; GET/DELETE
requests sign an empty body. The server checks secret presence, timestamp
tolerance (default 300 s), digest, signature (constant-time), JSON shape,
then claims the nonce in `dispatch_replays` (primary key) inside a transaction.
Failures: 401 for signature/timestamp/secret/digest, 409 for replay. The
static shared-worker-token authentication was removed.

Supabase Cron invokes `supabase/functions/scheduler-dispatch` (TypeScript),
which signs one dispatch call plus bounded worker ticks. See
`supabase/cron.sql` for setup and secret rotation. Cron lateness/duplication
is absorbed by PostgreSQL idempotency.

### Notifications and device commands

Notifications are durable in-app records with `notification_events` de-dupe;
no push delivery is claimed. Workflow worker events (approval required,
completed, failed) and scheduler events (executed/skipped/failed) emit them.
Device commands are a cloud-side contract: creation and delivery never imply
execution; only an authenticated acknowledgement from the owning device may
set `acked`/`failed`. Commands expire, dedupe by idempotency key and are
scoped by a composite device-user FK.

### M4C limitations

- No Supabase Cron/Edge Function was executed locally (no Deno/Docker); the
  TypeScript signing logic was compiled and verified to match the Python
  implementation byte-for-byte.
- FCM push delivery is not implemented; in-app notifications are durable.
- Approval/result push and deep links are deferred.
- Retention is conservative and manual/invoked via POST: it never deletes active
  workflows, pending approvals, audit logs or idempotency records still in
  their window.
- The Edge Function bounds total wall-clock time (`DISPATCH_MAX_TOTAL_SECONDS`,
  default 120 s) and worker ticks (max 20). Python and TypeScript canonical
  JSON agree for strings/objects/arrays; numeric float formatting can differ
  (e.g. `1.0`), but dispatch payloads are currently empty objects only.
- A denied or expired approval still fails the whole workflow (M4B behavior).
