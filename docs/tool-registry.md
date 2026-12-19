# BLITZ Tool Registry

Status: M4A implemented (typed registry, permissions, gateway, audit). The
approval lifecycle is M4B.
Related: [Agent specifications](./agent-specifications.md) ·
[Security model](./security-model.md) · [Execution engine](./execution-engine.md)

---

## 1. Purpose

The tool registry is the single allowlist of actions an agent may ever take.
Nothing executes outside it: not a device alarm, not a web fetch, not an email.
A tool is a versioned contract with a typed input, a typed output, a permission
tier, an execution target and an audit policy.

The registry lives in code (`shared/contracts/tools/*.json`) and is loaded by
the tool gateway. The database stores per-user permission overrides
(`tool_permissions`), never tool definitions.

## 2. Tool definition contract

```json
{
  "name": "calendar.event.create",
  "version": "1.0.0",
  "description": "Create a single calendar event on a connected account.",
  "platform": "cloud",
  "permission_tier": "T2",
  "default_policy": "approval_required",
  "input_schema": { "$ref": "schemas/calendar_event_create.input.json" },
  "output_schema": { "$ref": "schemas/calendar_event_create.output.json" },
  "idempotency": "provider_key",
  "timeout_seconds": 30,
  "retry_policy": "safe",
  "requires_integration": "google_calendar",
  "allowed_agents": ["executor"],
  "rate_limit": { "per_user": "10/hour" },
  "audit": { "redact_fields": ["attendees[].email"] }
}
```

Required fields: `name`, `version`, `description`, `platform`
(`cloud` | `device`), `permission_tier`, `default_policy`, `input_schema`,
`output_schema`, `idempotency`, `timeout_seconds`, `retry_policy`,
`allowed_agents`.

Rules:

- Names are `namespace.verb` (`device.alarm.create`), stable forever. Breaking
  input changes require a new major version, and old versions stay registered
  until no workflow references them.
- Input and output schemas are JSON Schema in `shared/contracts`, mirrored by
  Pydantic models on the server. Both must agree; a contract test enforces it.
- `allowed_agents` is an allowlist. Research cannot call `email.send` even if
  a web page begs it to.
- Unknown fields are rejected (`additionalProperties: false`).

M4A implementation: a `ToolDefinition` is a frozen dataclass holding
`tool_id`, `name`, `description`, `version`, `permission`, `risk_level`,
`requires_approval`, `timeout_seconds`, `idempotency`, `enabled`,
`rate_limit_per_minute` and the Pydantic `input_model`/`output_model`; JSON
Schema is derived from those models. Executors are separate callables, paired
with definitions only in `app.tools.catalog`. `allowed_agents` and
`retry_policy` are not implemented yet.

## 3. Permission tiers

| Tier | Meaning | Default policy | Examples |
|---|---|---|---|
| **T0** | Read-only, no user-visible side effect | `allowed` (rate limited) | `web.search`, `memory.search`, `calendar.events.list` |
| **T1** | Low-risk write, reversible or user-visible and easily undone | `allowed` | `device.alarm.create`, `memory.upsert`, `automation.create` |
| **T2** | Sensitive or externally visible side effect, destructive, or involving third parties | `approval_required` | `email.send`, `calendar.event.create`, `memory.delete` |
| **T3** | Prohibited. Never implemented. | - | Shell, payments, camera/mic capture, reading SMS/OTP |

Tier assignment is a security decision reviewed in the PR that adds the tool.
A tool cannot lower its own tier. `tool_permissions` may tighten a default
(e.g. force approval for alarms) or relax a T2 default only through an explicit,
expiring user grant - never automatically.

The M4A code uses the names `read_only`, `reversible`, `sensitive` and
`prohibited` for T0-T3. A prohibited definition can never be registered, and
a missing permission row means deny.

## 4. Registered tools (initial catalog)

### 4.1 Device tools (executed on Android, reported back)

| Tool | Tier | Idempotent | Timeout | Notes |
|---|---|---|---|---|
| `device.alarm.create` | T1 | yes (command id) | 30 s delivery | Requires exact-alarm permission; falls back to inexact + warning |
| `device.alarm.cancel` | T1 | yes | 30 s | |
| `device.timer.create` | T1 | yes | 30 s | |
| `device.reminder.create` | T1 | yes | 30 s | Notification-based reminder |
| `device.notification.show` | T1 | no (best effort) | 10 s | Non-critical UI notice |

Device tools are not executed by the cloud. The cloud creates a
`device_commands` row, pushes it via FCM, and waits for the Android
acknowledgement. The result payload comes from Android (OS return value or
exception), never from an assumption. Commands expire; a stale alarm is not
fired silently.

Android-side requirements:

- Validate the command id and user session before acting.
- Deduplicate by command id (Room cache) so a repeated FCM delivery cannot
  create two alarms.
- Check permissions at execution time (`canScheduleExactAlarms()`,
  `POST_NOTIFICATIONS`), and report a typed failure if unavailable.
- Re-register scheduled alarms after reboot from local storage.

### 4.2 Cloud tools

| Tool | Tier | Idempotent | Notes |
|---|---|---|---|
| `web.search` | T0 | n/a | Rate limited; results treated as untrusted |
| `web.fetch` | T0 | n/a | URL allowlist policy: http/https only, size and time limits |
| `memory.search` | T0 | n/a | **Implemented (M4A)** - scoped to the caller's user id |
| `system.get_current_time` | T0 | n/a | **Implemented (M4A)** - server UTC time only |
| `conversation.get_summary` | T0 | n/a | **Implemented (M4A)** - caller's conversations only |
| `memory.upsert` | T1 | yes (content hash) | Rejects secrets; deduplicates |
| `memory.delete` | T2 | yes | Destructive; approval required |
| `automation.create` | T1 | yes (client key) | Validates recurrence, timezone, per-user caps |
| `automation.update` | T1 | yes | Pause/resume/edit |
| `automation.cancel` | T1 | yes | Stops future occurrences; running execution is cancelled cooperatively |
| `notification.push` | T1 | no | Internal result delivery |
| `calendar.events.list` | T0 | n/a | Requires integration |
| `calendar.event.create` | T2 | provider key where supported | Approval required |
| `email.send` | T2 | **no** | Approval required; never retried after ambiguous failure |

**Implemented in M10:** `calendar.events` (T0), `calendar.availability` (T0),
`calendar.create` (T1), `calendar.update` (T1), `calendar.cancel` (T2),
`email.search` (T0), `email.read` (T0), `email.draft` (T1), `email.send` (T2).
Integration ownership comes from the JWT; tokens are encrypted at rest and
never returned to clients.

Only the tools marked **Implemented** exist in the running system.
Everything else in this table is a planned contract, not an available
capability.

### 4.3 Explicitly prohibited (T3)

- Arbitrary shell or code execution.
- Arbitrary HTTP requests outside `web.fetch` policy.
- Payments, purchases, banking.
- Reading SMS, OTP codes, call logs, contacts dumps.
- Camera or microphone capture without a user-visible foreground session.
- Location tracking or history access.
- Installing/uninstalling apps, accessibility automation of other apps.
- Anything that would let an agent approve its own action.

## 5. Tool gateway

Every tool call goes through one gateway (FastAPI). Agents never call adapters
directly.

```mermaid
sequenceDiagram
    participant E as Executor
    participant G as Tool Gateway
    participant P as Policy (DB)
    participant A as Approval
    participant X as Adapter
    participant L as Audit Log

    E->>G: call(tool, input, idempotency_key, task_execution_id)
    G->>G: registry lookup + JSON Schema validation
    G->>P: permission decision (tool_permissions / default)
    alt denied
        G->>L: status=denied
        G-->>E: PERMISSION_DENIED
    else approval required
        G->>A: create approval_request (input_hash)
        G-->>E: REQUIRES_APPROVAL (workflow pauses)
    else allowed
        G->>G: idempotency claim (unique key)
        G->>X: execute with timeout + cancellation
        X-->>G: result or typed error
        G->>L: status + redacted input/output
        G-->>E: result
    end
```

Deterministic checks, in order: authenticated user → registry entry →
input schema → tier policy → approval grant → idempotency → quota → execute →
audit. The LLM is never in this path.

### 5.1 Implemented M4A lifecycle

Order: registry lookup → strict argument validation → canonical argument hash
→ enabled check → permission evaluation inside the gateway → idempotency
claim → durable per-tool rate limit → timeout-bounded execution → final
record + audit row.

- Once a tool and its arguments are validated, every outcome is recorded in
  `tool_execution_records`: `denied`, `approval_required`, `rate_limited`,
  `succeeded`, `failed`, `timed_out` or `ambiguous`. Unknown tools and invalid
  arguments are rejected before anything is written - untrusted payloads are
  not stored.
- Raw arguments are never stored; `argument_hash` is SHA-256 over canonical
  JSON (sorted keys, compact separators, UTF-8, NaN rejected).
- Executors run outside any database transaction. Durable state is written
  before and after execution. A crash leaves a `running` record; a replay
  treats it as ambiguous rather than re-executing.
- Executor output is validated against the declared output model before
  success is recorded. The gateway never reports success early.

## 6. Approvals

- T2 tools create an `approval_requests` row with a redacted input preview and
  `input_hash` = SHA-256 of canonical `(user_id, task_execution_id, tool_name,
  version, validated_input)`.
- The user decides in the Android UI (or web later) through the API. The
  decision endpoint validates ownership and status; agents have no route to
  it.
- When the workflow resumes, the gateway verifies the approval row: same task
  execution, same tool, same input hash, `approved`, unexpired, unconsumed.
  It then mints a short-lived token in-process, validates it, marks the row
  consumed, and executes exactly once. The raw token is never persisted,
  logged, or sent to an LLM.
- Changing any input byte invalidates the approval. Re-asking requires a new
  request.
- Denial is terminal for that step; the workflow records the reason and
  notifies the user.

M4A status: the approval lifecycle is **not implemented yet**. Sensitive tools
return `APPROVAL_REQUIRED` and are recorded as such; users can only self-grant
read-only/reversible tools.

M4B status: approvals are now durable. The worker creates a bound request for
a sensitive step; the gateway consumes it atomically before execution; denial
or expiry fails the step. There is still no push notification or on-denial
branch (M4C).

M4C status: scheduled runs reuse this path unchanged. A scheduled workflow
instance re-checks current tool permissions at execution time through the
M4A gateway; revocation after planning blocks the next step. Sensitive steps
still require the same human approval. Device commands never execute arbitrary
tools - only the explicit `device.*` allowlist in
`app/services/device_commands.py`, and only a device ack confirms execution.

## 7. Idempotency

| `idempotency` value | Behavior |
|---|---|
| `provider_key` | Pass a stable key to the external API; retry safely with the same key |
| `command_id` | Device dedupes by `device_commands.id` |
| `content_hash` | Memory upsert compares content hash |
| `none` | Never retried after an ambiguous failure; user decides |

The gateway records `(user_id, idempotency_key)` uniquely in
`tool_audit_logs`. A replay returns the stored result instead of executing
again. If the first attempt crashed mid-flight, the audit row's status tells
the gateway whether the outcome is known; if not, the step pauses rather than
guessing.

M4A implements the modes `required`, `supported` and `none`. The unique key
lives on `tool_execution_records`. A replay of a succeeded key returns the
stored result; a replay of a `running` record returns `AMBIGUOUS_OUTCOME`; a
replay of a failed record returns `IDEMPOTENCY_CONFLICT` (retry with a new
key).

## 8. Rate limits and quotas

Defaults (configuration, not hard-coded): per user per tool, enforced in the
gateway and backed by `provider_usage`/audit counts.

| Tool | Default |
|---|---|
| `web.search` | 10/minute, 200/day |
| `web.fetch` | 20/minute, 300/day |
| `email.send` | 5/hour, 20/day |
| `calendar.event.create` | 10/hour |
| `device.alarm.create` | 20/day |
| `automation.create` | 10/day |
| All LLM-backed agent calls | Global per-user daily budget (`daily_ai_request_limit`) |

When a quota is exhausted, the tool returns a typed `RATE_LIMITED` error with
a retry hint. It never silently drops the action.

M4A enforces `rate_limit_per_minute` per user and tool by counting durable
execution records - no in-memory counters. The demonstration tools use 60/min
(time) and 30/min (memory search, conversation summary).

## 9. Adding a tool - checklist

1. Justify the need and assign a tier; T2+ requires a security review note.
2. Define input/output JSON Schema in `shared/contracts/tools/`.
3. Mirror it with a Pydantic model and add a contract test.
4. Implement the adapter with timeout, cancellation and typed errors.
5. Decide idempotency honestly (if the provider has no key, say `none`).
6. Define redaction rules for audit logs.
7. Add rate limits and, if needed, an integration requirement.
8. Register the definition and executor in `app.tools.catalog` - the only
   registration point.
9. Add unit tests: valid input, invalid input, permission denied, approval
   path, timeout, replay.
10. Update this document.

## 10. Registry invariants

- No tool exists outside the registry - not for "debugging", not for admins.
- T3 entries are documented refusals, not executable stubs.
- A tool never receives raw credentials; adapters resolve them server-side.
- Tool output is untrusted data: it is labeled and never concatenated into
  system instructions.
- Every execution that reaches the gateway with a valid tool and arguments has
  an audit row, including denials and timeouts. Unknown tools and invalid
  arguments are rejected before recording.
