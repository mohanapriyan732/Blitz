# BLITZ API Reference

Status: M2. Base path `/v1` (versioned), plus system endpoints.
Interactive OpenAPI: `/docs` and `/openapi.json` when the service runs.

Related: [Backend data access](./backend-data-access.md) ·
[Database design](./database-design.md) · [Security model](./security-model.md)

---

## 1. Authentication

All `/v1/*` endpoints require a Supabase access token:

```
Authorization: Bearer <supabase-jwt>
```

The API verifies signature (JWKS), issuer, audience and expiry, and derives the
user id from the `sub` claim. **A user id supplied in a body, path or header is
never trusted** - unknown body fields are rejected with `422`.

Missing/invalid/expired tokens always return `401` with
`WWW-Authenticate: Bearer`.

## 2. Error envelope

Every error uses one shape:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Conversation not found",
    "details": null
  }
}
```

| Code | Typical status |
|---|---|
| `UNAUTHORIZED` | 401 |
| `FORBIDDEN` | 403 |
| `NOT_FOUND` | 404 |
| `METHOD_NOT_ALLOWED` | 405 |
| `VALIDATION_ERROR` | 400, 422 |
| `CONFLICT` | 409 |
| `PAYLOAD_TOO_LARGE` | 413 |
| `RATE_LIMITED` | 429 |
| `QUOTA_EXCEEDED` | 429 |
| `CONTEXT_TOO_LARGE` | 422 |
| `PROVIDER_RATE_LIMITED` | 429 |
| `PROVIDER_UNAVAILABLE` | 503 |
| `PROVIDER_TIMEOUT` | 504 |
| `PROVIDER_INVALID_RESPONSE` | 502 |
| `SERVICE_UNAVAILABLE` | 503 |
| `DATABASE_UNAVAILABLE` | 503 |
| `INTERNAL_ERROR` | 500 |

Tool gateway errors use their own normalized codes: `UNKNOWN_TOOL` (404),
`INVALID_ARGUMENTS` (422), `IDEMPOTENCY_KEY_REQUIRED` (422), `PERMISSION_DENIED`
(403), `TOOL_DISABLED` (403), `APPROVAL_REQUIRED` (409), `IDEMPOTENCY_CONFLICT`
(409), `AMBIGUOUS_OUTCOME` (409), `RATE_LIMITED` (429), `TEMPORARY_FAILURE`
(503), `PERMANENT_FAILURE` (502), `TIMEOUT` (504).

Validation `details` contain only `loc`, `type` and `msg` - never the rejected
input value. Cross-user and nonexistent resources return the **same** `404`, so
existence is not leaked.

## 3. Pagination

List endpoints share query parameters:

| Parameter | Range | Default |
|---|---|---|
| `limit` | 1-100 | 50 |
| `offset` | 0-100000 | 0 |

Response:

```json
{ "items": [], "limit": 50, "offset": 0, "has_more": false }
```

Ordering is documented per endpoint and is deterministic (tie-broken by id).
Invalid values return `422`.

## 4. Limits and rate limiting

| Limit | Value |
|---|---|
| Request body | 1 MiB (configurable) |
| Message content | 8,000 characters |
| Memory content | 4,000 characters |
| Conversation title | 500 characters |
| Device name | 100 characters |
| Requests per user | 120/minute (in-memory, per instance) |

The rate limiter is real but single-instance; a distributed limiter is planned
before multi-instance deployment. Exceeding it returns `429` with
`Retry-After`.

## 5. Endpoints

### System (public)

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness. No database access. Always `200` when the process is up. |
| GET | `/health/database` | Database reachability, latency and pool stats. `200` up, `503` down. Never exposes the DSN. |

### Identity

| Method | Path | Description |
|---|---|---|
| GET | `/v1/me` | The caller's identity (`user_id`, `email`, `role` from the JWT) and profile (`display_name`, `timezone`, `locale`, `preferences`, `daily_ai_request_limit`, timestamps). |

### Devices

| Method | Path | Description |
|---|---|---|
| GET | `/v1/devices` | Active devices of the caller, paginated. FCM tokens are never returned. |
| POST | `/v1/devices` | Register a device. `201`; `409` if the FCM token is already registered. |
| PUT | `/v1/devices/{device_id}/push-token` | Register/rotate the FCM token of an owned device. `204`; `404` if not owned. Detaches the token from stale rows. |
| DELETE | `/v1/devices/{device_id}/push-token` | Remove the push token. `204`; `404` if not owned. |
| DELETE | `/v1/devices/{device_id}` | Deactivate and revoke the push token. `204`; `404` if not owned/missing. |

`POST` body:

```json
{
  "device_name": "Pixel 9",
  "platform": "android",
  "app_version": "0.1.0",
  "android_sdk": 35,
  "fcm_token": "...",
  "timezone": "Europe/Berlin"
}
```

`platform` is one of `android`, `web`, `ios`; `android_sdk` 21-100.

### Conversations

| Method | Path | Description |
|---|---|---|
| POST | `/v1/conversations` | Create. `201`. Body: `{"title": "optional"}`. |
| GET | `/v1/conversations` | List own conversations (`include_archived=false` by default), paginated, most recently active first. |
| GET | `/v1/conversations/{conversation_id}` | Fetch one. `404` if not owned/missing. |
| DELETE | `/v1/conversations/{conversation_id}` | Delete and cascade messages. `204`. |

### Messages

| Method | Path | Description |
|---|---|---|
| POST | `/v1/conversations/{conversation_id}/messages` | Persist a **user** message. `201`; `200` on idempotent replay. |
| GET | `/v1/conversations/{conversation_id}/messages` | Own messages, newest first, paginated. |

`POST` body:

```json
{ "content": "hello", "client_message_id": "optional-retry-key" }
```

With `client_message_id`, retries are idempotent: the original message is
returned (status `200`) and no duplicate is created. The id is unique per
conversation. No assistant/LLM response is generated by this endpoint (use
`/chat`).

`reply_to_message_id` is set on assistant messages only.

### Chat (AI conversation)

| Method | Path | Description |
|---|---|---|
| POST | `/v1/conversations/{conversation_id}/chat` | Persist the user message, retrieve context/memories, invoke the Chief, persist and return the assistant reply. |
| POST | `/v1/conversations/{conversation_id}/chat/stream` | Same pipeline, streamed as Server-Sent Events. |

`POST` body:

```json
{ "content": "hello", "client_message_id": "optional-retry-key" }
```

JSON response (`/chat`):

```json
{
  "user_message": { "...": "MessageResponse" },
  "assistant_message": { "...": "MessageResponse" },
  "provider": "gemini",
  "model": "gemini-2.5-flash",
  "intent": "QUESTION",
  "usage": { "input_tokens": 120, "output_tokens": 40 },
  "replayed": false
}
```

Behavior:

- The user message is persisted before generation. If generation fails, no
  assistant message is written and the error is returned; retrying with the
  same `client_message_id` reuses the user message and regenerates.
- With `client_message_id`, a completed request replays the stored assistant
  reply without another LLM call (`"replayed": true`).
- Provider fallback is bounded (configured order, at most one retry per
  provider). Rate limits cool the provider down instead of retrying.
- Token counts are `null` when the provider did not report them.
- The Daily AI quota (`429 QUOTA_EXCEEDED`) is checked per user.

#### SSE protocol (`/chat/stream`)

`Content-Type: text/event-stream`. Events, in order:

```
event: start
data: {"conversation_id":"...","user_message_id":"..."}

event: delta
data: {"text":"partial text"}

event: done
data: {"assistant_message":{...},"provider":"gemini","model":"...","usage":{"input_tokens":10,"output_tokens":5}}
```

or, on generation failure after the stream started:

```
event: error
data: {"code":"PROVIDER_UNAVAILABLE","message":"The AI provider is unavailable right now."}
```

Rules:

- `start` is always first; `done` or `error` is always last.
- Deltas are real provider tokens, never artificially split text.
- The assistant message is persisted only after the stream completes. An
  `error` event or a client disconnect leaves no assistant message.
- Request validation, conversation ownership, quota and context errors happen
  before the stream starts and use the normal JSON error envelope.
- Reconnect/retry: resend the same request with the same `client_message_id`.
  If a reply was stored, the stream returns `start` + `done` immediately. If
  not, generation restarts. There is no server-side resume of a partially
  streamed response - a reconnect starts a new generation attempt.
- Concurrent retries of the same request may both call the provider, but the
  unique reply constraint ensures one stored assistant message.

### Memories

| Method | Path | Description |
|---|---|---|
| POST | `/v1/memories` | Create an explicit memory. `201`. `source` is server-controlled (`manual`). |
| GET | `/v1/memories` | Active memories, paginated; filters `kind`, `q` (full-text), `archived`. |
| GET | `/v1/memories/{memory_id}` | One owned, non-deleted memory. `404` otherwise. |
| PATCH | `/v1/memories/{memory_id}` | User correction (`kind`, `content`, `importance`, `expires_at`, `review_at`). Marks `origin=user_corrected`. |
| POST | `/v1/memories/{memory_id}/archive` | Archive: retained, excluded from retrieval. |
| DELETE | `/v1/memories/{memory_id}` | Soft delete (`deleted_at`), hidden immediately. `204`. |
| DELETE | `/v1/memories/{memory_id}/permanent` | Permanent delete. `204`. |
| DELETE | `/v1/memories` | Clear all of the caller's memories. Returns `{"deleted": n}`. |
| GET/PATCH | `/v1/memories/preferences` | Read/update `{"auto_extraction": bool}`. |

`POST` body:

```json
{ "kind": "preference", "content": "likes tea", "importance": 4 }
```

`kind` ∈ `preference`, `fact`, `episodic`, `instruction`, `goal`, `project`;
`importance` 1-5. The owner always comes from the verified JWT; `user_id` is
not accepted in any body. Cross-user ids return `404`.

### Integrations (M10)

| Method | Path | Description |
|---|---|---|
| GET | `/v1/integrations` | Connected accounts of the caller. Tokens are never returned. |
| POST | `/v1/integrations/google/authorize` | Returns `{authorization_url, expires_at}` for the system browser. `503` when OAuth is not configured. |
| GET | `/v1/integrations/google/callback` | Browser redirect target (no JWT). Identity comes from the single-use hashed `state`; returns an HTML page linking back to `blitz://integrations`. |
| DELETE | `/v1/integrations/{integration_id}` | Revoke the provider token, delete stored credentials, mark the row revoked. `204`; `404` if not owned. |

Token exchange, refresh and revocation happen server-side. `INTEGRATION_TOKEN_KEY`
encrypts tokens at rest; `google_oauth_*` settings configure the OAuth client.
The callback is state-protected (SHA-256 hash, single use, short TTL) and replays
are rejected.

Google tools (permission tiers in the tool registry): `calendar.events`,
`calendar.availability`, `calendar.create`, `calendar.update`, `calendar.cancel`
(approval), `email.search`, `email.read`, `email.draft`, `email.send` (approval).

### Planning (M11)

| Method | Path | Description |
|---|---|---|
| POST | `/v1/plans/preview` | One LLM call. Body `{"instruction": "..."}`. Returns a persisted `PlanDraftResponse` (plan or clarification questions). |
| GET | `/v1/plans` | The caller's drafts, paginated. |
| GET | `/v1/plans/{plan_id}` | One owned draft. |
| POST | `/v1/plans/{plan_id}/clarify` | One additional LLM call. Body `{"answers": [...]}` (one per question). |
| POST | `/v1/plans/{plan_id}/execute` | No LLM call: revalidates the stored plan and starts a durable workflow. Returns `{workflow_id, execution}`. |
| DELETE | `/v1/plans/{plan_id}` | Discard a non-executed draft. `204`. |

A plan response includes `intent`, `constraints`, `risk_level`,
`approval_steps`, `needs_clarification` and `questions`. Risk is computed
server-side from tool definitions. Execution goes through the same validated
`WorkflowService`/worker/gateway path, so permissions and approvals are never
bypassed.

### Proactive suggestions (M12)

| Method | Path | Description |
|---|---|---|
| GET | `/v1/proactive/suggestions` | The caller's suggestions; `status` = pending/dismissed/expired, paginated. |
| POST | `/v1/proactive/suggestions/{id}/dismiss` | Dismiss one suggestion. `204`; `404` if not owned. |
| GET | `/v1/proactive/preferences` | Master switch, category switches, quiet hours and daily cap. |
| PATCH | `/v1/proactive/preferences` | Update any of those fields. |

Suggestions are derived from durable data (approvals, workflows, goals,
automations, calendar when connected), carry an auditable `reason`, are
deduplicated by stable keys and never execute an action. Generation runs from
the signed `/internal/proactive/tick` (driven by the scheduler Edge Function),
bounded per tick; pushes respect the `proactive_suggestion` notification
category, quiet hours and the daily cap.

### Multi-agent runs (M13)

| Method | Path | Description |
|---|---|---|
| POST | `/v1/agents/runs` | Create a durable bounded run. Body `{"request": "..."}`. `201`. |
| GET | `/v1/agents/runs` | The caller's runs, paginated. |
| GET | `/v1/agents/runs/{run_id}` | One owned run with its steps. |
| POST | `/v1/agents/runs/{run_id}/cancel` | Cancel a queued/running/waiting run. |
| POST | `/v1/agents/runs/{run_id}/resume` | Answer a waiting agent. Body `{"answer": "..."}`; the next tick continues. |

Runs are advanced by the signed `/internal/agents/tick` (one bounded LLM call per
run per tick, fenced lease, checkpoint persisted after every step). Agents have
explicit roles and read-only tool allowlists; proposed tool calls execute only
through the tool gateway, and non-read-only actions are refused in favour of the
workflow approval path. The graph is server-controlled, so agent output can
never add agents or loop delegation.

### Long-running projects (M14)

| Method | Path | Description |
|---|---|---|
| POST | `/v1/projects` | Create a project with goal, constraints and completion criteria. |
| GET | `/v1/projects` | The caller's projects with progress summaries, paginated. |
| GET | `/v1/projects/{id}` | Full project: milestones, tasks, history and summary. |
| PATCH | `/v1/projects/{id}` | Edit title/goal/constraints/criteria while open. |
| POST | `/v1/projects/{id}/pause`, `/resume`, `/cancel` | Lifecycle controls. |
| POST | `/v1/projects/{id}/verify` | User confirms written criteria with a note. Never inferred. |
| POST | `/v1/projects/{id}/milestones` | Add a milestone. |
| POST | `/v1/projects/{id}/tasks` | Add a task (`manual` or `agent`, dependencies, approval flag). |
| POST | `/v1/projects/{id}/tasks/{task}/approve`, `/complete`, `/retry` | Task interventions. |
| POST | `/v1/projects/{id}/notes` | Append durable project memory. |

The signed `/internal/projects/tick` advances at most one durable action per
project: it synchronizes agent-backed tasks, promotes or blocks tasks by
dependency, enforces approval gates, and starts at most one eligible agent task.
Projects are never auto-completed; `verify` is an explicit user act.

### Privacy lifecycle (M16)

| Method | Path | Description |
|---|---|---|
| GET | `/v1/privacy/export` | Bounded JSON export of the caller's data (no tokens or credentials). |
| DELETE | `/v1/privacy/account` | Body `{"confirm": "DELETE"}`. Revokes integrations, deletes the auth user (cascades all app data). `204`; `503` if not configured. |

Details, retention and deletion semantics: `docs/privacy.md`.

### Tools (M4A)

| Method | Path | Description |
|---|---|---|
| GET | `/v1/tools` | Catalog of registered tools with the caller's effective permission. |
| GET | `/v1/tools/{tool_id}` | Public metadata and input/output schemas of one tool. |
| POST | `/v1/tools/{tool_id}/execute` | Execute an allowed tool. Body: `{"arguments": {...}}`; optional `Idempotency-Key` header. |
| GET | `/v1/tool-executions` | The caller's execution history (metadata only), paginated. |
| PUT | `/v1/tools/{tool_id}/permission` | Grant/deny a non-sensitive tool for the caller: `{"decision": "allowed"|"denied"}`. |
| DELETE | `/v1/tools/{tool_id}/permission` | Revoke the caller's grant (idempotent, effective immediately). |

Execution response:

```json
{
  "execution_id": "uuid",
  "tool_id": "system.get_current_time",
  "status": "succeeded",
  "output": { "utc_time": "...", "epoch_seconds": 0 },
  "duration_ms": 3,
  "replayed": false
}
```

Rules:

- Missing permission means deny; there is no permissive default.
- Prohibited tools can never be registered or granted.
- Sensitive tools cannot be self-granted; they require the (future)
  approval flow and return `409 APPROVAL_REQUIRED` in M4A.
- Repeating a request with the same `Idempotency-Key` returns the stored
  result (`replayed: true`) without executing again.
- History items expose the argument hash and outcome, never raw arguments or
  results.

### Workflows (M4B)

| Method | Path | Description |
|---|---|---|
| POST | `/v1/workflows/plan` | Turn an instruction into a validated plan (LLM proposal only, nothing executes). |
| POST | `/v1/workflows` | Persist a re-validated plan as a ready workflow. |
| GET | `/v1/workflows` | The caller's workflows, paginated. |
| GET | `/v1/workflows/{workflow_id}` | Workflow detail with steps. |
| POST | `/v1/workflows/{workflow_id}/start` | Create the durable execution. |
| POST | `/v1/workflows/{workflow_id}/pause` | Pause future steps. |
| POST | `/v1/workflows/{workflow_id}/resume` | Resume. |
| POST | `/v1/workflows/{workflow_id}/cancel` | Cancel the workflow and open approvals/steps. |
| GET | `/v1/workflows/{workflow_id}/executions` | Execution history. |

Planning requires the caller to have granted permission for every referenced
tool. Plans are capped at 8 steps, must reference registered enabled tools,
validate all arguments, have acyclic dependencies and contain no prohibited
actions. A client-submitted plan is fully re-validated before saving.

### Approvals (M4B)

| Method | Path | Description |
|---|---|---|
| GET | `/v1/approvals` | Pending approvals of the caller (paginated). |
| GET | `/v1/approvals/{approval_id}` | One approval, owner only. |
| POST | `/v1/approvals/{approval_id}/approve` | Approve; only the owner, only while pending and unexpired. |
| POST | `/v1/approvals/{approval_id}/reject` | Deny; the step and workflow fail. |

Approval is bound to the exact tool, version and canonical argument hash. The
LLM cannot approve; the worker cannot approve its own action; a decision is
single-use and consumed by the gateway.

### Internal dispatch (M4C)

`POST /internal/dispatch/tick` - claim due automations and create bounded work.
`POST /internal/worker/tick` - execute one workflow step (M4B).
`GET /internal/ops/metrics` - operational counts.
`POST /internal/retention/run` - conservative retention pass (mutating, so POST).

All require the HMAC headers documented in `docs/execution-engine.md`:

```text
X-Dispatch-Timestamp: <unix seconds>
X-Dispatch-Nonce: <unique request id>
X-Dispatch-Body-Digest: <sha256 of canonical JSON body>
X-Dispatch-Signature: <hex HMAC-SHA256>
```

Invalid/stale/replayed requests return 401/409 with codes
`INVALID_SIGNATURE`, `BODY_DIGEST_MISMATCH`, `STALE_REQUEST`,
`SIGNING_SECRET_MISSING`, `REPLAYED_NONCE`.

### Automations (M4C)

| Method | Path | Description |
|---|---|---|
| POST | `/v1/automations` | Create a one-time or recurring schedule for an owned workflow. |
| GET | `/v1/automations` | List the caller's schedules (paginated). |
| GET | `/v1/automations/{id}` | Get one schedule. |
| PUT | `/v1/automations/{id}` | Update schedule, timezone, misfire policy; recomputes `next_run_at`. |
| POST | `/v1/automations/{id}/pause|resume|cancel` | Lifecycle operations. |
| GET | `/v1/automations/{id}/occurrences` | Paginated occurrence history. |

`POST` body:

```json
{
  "title": "Daily briefing",
  "workflow_id": "uuid",
  "schedule": {"freq": "weekly", "byweekday": [0], "hour": 9, "minute": 0},
  "timezone": "Europe/Berlin",
  "misfire_policy": "skip",
  "max_catch_up": 3
}
```

### Notifications (M4C/M9)

`GET /v1/notifications` (paginated, `unread_only` filter),
`GET /v1/notifications/{id}`,
`POST /v1/notifications/{id}/read`,
`POST /v1/notifications/read-all`,
`GET /v1/notifications/preferences`,
`PATCH /v1/notifications/preferences`.

Preferences body (all fields optional): `push_enabled`, `workflow_completed`,
`workflow_failed`, `approval_required`, `automation`, `system_alert`.

Delivery: FCM data messages carry only `v`, `notification_id` and `type`; the
client fetches the authoritative notification. Delivery state lives in
`notification_deliveries` (queued/sending/sent/retrying/failed/skipped) and is
advanced by the signed internal `POST /internal/push/tick`. `sent` means FCM
accepted the message - it does not mean the user saw or read it. Without FCM
credentials, notifications remain available in-app.

### Device commands (M4C)

| Method | Path | Description |
|---|---|---|
| POST | `/v1/devices/commands` | Create a command for an owned device (allowlisted `device.*` tool). |
| GET | `/v1/devices/commands` | List own commands (filter by device/status, paginated). |
| POST | `/v1/devices/commands/poll?device_id=...` | Authenticated device retrieval; claims pending commands. |
| GET | `/v1/devices/commands/{id}` | Get one command. |
| POST | `/v1/devices/commands/{id}/ack?device_id=...` | Acknowledge with `{"result": {...}}` or `{"error_category": "..."}`. |

Creation/delivery never mark a command executed; only the owning device's
acknowledgement sets `acked`/`failed`.

## 6. Status codes summary

`200` read/replay · `201` created · `204` deleted · `400` malformed request ·
`401` unauthenticated · `404` missing/not owned · `409` conflict ·
`413` body too large · `422` validation · `429` rate limited/quota ·
`500` unexpected · `502` invalid provider response · `503` provider/service/
database unavailable · `504` provider timeout.

## 7. Not in M3

Tool execution, device/alarm actions, automations and the scheduler,
multi-agent planning, email/calendar writes, memory search by meaning
(embeddings), and the Android app.
