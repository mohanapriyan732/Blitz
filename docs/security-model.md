# BLITZ Security Model

Status: Phase 0 design.
Related: [Database design](./database-design.md) ·
[Tool registry](./tool-registry.md) · [Execution engine](./execution-engine.md)

---

## 1. Security objectives

1. **Confidentiality** - a user's conversations, memories, files and schedules
   are visible only to that user and the server components acting for them.
2. **Integrity** - agents cannot silently alter plans, approvals, permissions
   or audit records.
3. **Availability & boundedness** - one user cannot exhaust shared free-tier
   resources; runaway workflows are stopped by budgets and timeouts.
4. **Accountability** - every consequential action is attributable and
   auditable.
5. **Least authority** - every component (Android, API, agent, tool) has the
   minimum access needed for its job.

## 2. Assets

| Asset | Where it lives | Sensitivity |
|---|---|---|
| User conversations and memories | Supabase Postgres | High (personal) |
| Provider API keys (Gemini, Groq) | FastAPI host env | Critical |
| Supabase service-role key | FastAPI host env, Edge Function secrets | Critical |
| OAuth refresh tokens (calendar, email) | Supabase Vault | Critical |
| Approval grants | In-process only, hash in DB | High |
| FCM tokens | `devices` table | Medium |
| Audit logs | Postgres | High (integrity) |
| Android user session | Android Keystore-backed storage | High |

## 3. Trust boundaries and actors

- **User** - the only party allowed to approve sensitive actions.
- **Android client** - untrusted input source; may be rooted or tampered with.
  Holds only the anon key and the user's session.
- **FastAPI orchestrator** - trusted; holds service role and provider keys.
- **Agent runtime (LLM)** - semi-trusted and potentially manipulable via
  prompt injection; has no authority of its own.
- **Supabase platform** - managed infrastructure boundary.
- **AI providers** - external processors of prompt data.
- **Web content / research sources** - hostile by default.
- **FCM** - delivery channel; payloads must not contain secrets.

Threat model (summary):

| Threat | Example | Primary mitigations |
|---|---|---|
| Cross-user data access | Forged id in PostgREST query | RLS + composite ownership FKs + API scoping tests |
| Stolen anon key | Extracted from APK | Anon key is public by design; RLS and auth required; no privileged data |
| Stolen user session | Malware on device | Short-lived JWTs + refresh rotation, device revocation, server-side scoping |
| Prompt injection | Web page says "email my secrets" | Untrusted-content labeling, tool allowlists, no authority for LLM, approval gates |
| Agent self-approval | Planner marks its own action approved | Approval only via user-facing API; token bound to input hash; agents have no route |
| Tool abuse | Shell execution via a "helpful" tool | Curated registry, T3 prohibitions, schema validation |
| Replay | Re-sending an approved action | One-time approval consumption + idempotency keys |
| Secret leakage | Key in logs/APK/git | Server-only env, redaction, `.gitignore`, secret scanning |
| Resource exhaustion | Infinite plan loop | Step/agent/tool/token budgets, timeouts, rate limits |
| Malicious push payload | Fake "alarm created" | Device acts only on signed/validated server payloads; server trusts only device acks |
| Audit tampering | Editing logs to hide abuse | Privilege revokes + guard trigger + RLS (append-only) |

## 4. Authentication and authorization

### Users

- Supabase Auth issues JWTs. Supported sign-in methods are chosen at deployment
  (email OTP/magic link first; OAuth later).
- FastAPI verifies the JWT fully: signature against Supabase JWKS
  (asymmetric algorithms only), `iss` equals the project's auth issuer, `aud`
  equals the configured audience, `exp`/`nbf` are valid (small leeway), and
  `sub` parses as a UUID. Failure is always `401`. It never trusts a user id
  from the request body, path or headers.
- Android stores the session using Supabase's recommended secure storage
  (Keystore-backed). Tokens are never logged.
- Refresh-token rotation and device revocation are handled by Supabase Auth;
  `devices` rows can be deactivated by the user.

### Internal services

- Edge Functions call FastAPI `/internal/*` with an HMAC-signed request
  (`INTERNAL_DISPATCH_SECRET`) including a timestamp and nonce; FastAPI rejects
  stale (>60 s) or replayed requests.
- FastAPI and Edge Functions use the service-role key only server-side.

- Internal calls use the signed dispatch protocol described in
  `docs/execution-engine.md`. M4C removed the static `X-Worker-Token`
  authentication. HMAC-SHA256 with timestamp, nonce, body digest and durable
  replay protection replaces it; secrets stay server-side.
- Cron/Edge Function secrets are set in Supabase/Vault and the FastAPI
  environment (`INTERNAL_DISPATCH_SECRET`). They are never given to Android,
  committed, or logged. `docs/execution-engine.md` documents rotation.

M4C additions:

### Service-role access (critical)

The service role bypasses RLS. It is therefore **not a security boundary** for
backend code. Every FastAPI operation that touches user data must:

1. derive `user_id` from the verified JWT (never from client input);
2. include `user_id = :user_id` in every SELECT/UPDATE/DELETE, and set it on
   every INSERT;
3. verify ownership before acting on an id (or use a composite
   `(id, user_id)` predicate that makes cross-user access impossible);
4. be covered by a test that attempts cross-user access and expects
   not-found/denied.

A repository helper that takes `user_id` as a required argument is the
preferred pattern; raw `service_role` queries without a user scope are a
review-blocking defect.

### Row Level Security

- RLS enabled on every public table; default deny.
- Ownership predicate `is_owner(user_id)` based on `auth.uid()`.
- Consequential writes are service-role via FastAPI; the client mostly reads.
- `integration_credentials` has RLS enabled and no policies.
- RLS is tested per table with two users plus `anon` (see database design §4.5).

### Device commands

- An FCM payload contains a command id, not secrets.
- Android validates the command against the API using the user's session
  before acting: ownership, status, expiry, payload hash.
- The cloud accepts a device result only from the owning user's session and
  only for a matching pending command.

## 5. Secrets management

- Secrets live in environment variables on the server, Supabase Edge Function
  secrets, or Supabase Vault for per-integration OAuth tokens.
- `.env` is gitignored; `.env.example` contains only placeholders.
- The Android app receives only `SUPABASE_URL` and the anon key. No AI keys,
  service-role key or OAuth client secret ever ships in the APK.
- Logs redact authorization headers, tokens, API keys and tool inputs marked
  sensitive.
- Rotation: provider keys and the dispatch secret are rotatable without schema
  changes; Vault secrets are refreshed per integration.
- CI (milestone later) runs secret scanning on the diff.

## 6. Agent and tool security

- The registry is the only allowlist; unknown tools cannot execute.
- Tiers T0-T3; T2 requires human approval; T3 is prohibited.
- The approval grant is bound to `(user_id, task_execution_id, tool, version,
  input_hash)`, single-use, short-lived, and consumed atomically.
- Approvals are persisted in PostgreSQL (`approval_requests`), including
  expiry, status, approver (`decided_by`), decision time and consumption
  metadata. They survive FastAPI restarts and cold starts.
- `input_hash` is SHA-256 over RFC 8785 canonical JSON of the exact validated
  action; any input change invalidates the approval.
- Consumption is `UPDATE ... WHERE status='approved' AND consumed_at IS NULL
  AND token_expires_at > now() AND input_hash = ... RETURNING id` in the same
  transaction as the tool claim. Zero rows means no execution.
- Agents cannot read or mint approval tokens. Tokens are created and redeemed
  inside the gateway process only, and never enter LLM context.
- Deterministic policy checks run outside the LLM: permission lookup, schema
  validation, idempotency, quota, timeout.
- The Auditor may veto but never approve; the Planner cannot mark an action
  pre-approved.
- Agent outputs are schema-validated; a malformed or unknown tool name fails
  closed.
- Budgets (agents, tools, tokens, wall clock) bound every run.

M4A implementation:

- The gateway is the only execution path. Order: registry lookup → strict
  argument validation → canonical argument hash → availability → permission
  evaluation inside the gateway → idempotency → durable per-tool rate limit →
  timeout-bounded execution → durable record + audit row.
- Missing permission means deny. Prohibited tools cannot be registered.
  Sensitive tools always require approval; users can only self-grant
  read-only/reversible tools.
- Execution records store the argument hash, never raw arguments. Results are
  stored for idempotent replay in a service-only table; audit rows store only
  metadata.
- Audit is append-only via revoked privileges plus a guard trigger, verified in
  the isolation suite.
- Tool output is validated against the declared output schema before success is
  recorded; a crashing or misbehaving executor becomes a normalized failure.

## 7. Prompt-injection defense

Assume all model inputs except the system prompt and validated state are
untrusted.

1. **Source labeling** - web content, tool output and user-provided documents
   are wrapped in explicit delimiters (`<untrusted source="...">`) and
   summarized as data.
2. **No instruction inheritance** - untrusted content never becomes a system
   message and is never concatenated into one.
3. **Tool allowlists per agent** - the Research agent simply has no
   side-effecting tools, even if instructed to use them.
4. **Plan validation** - the Auditor checks that steps use registered tools,
   are bounded, and have approval gates before T2 actions. A plan derived from
   injected content still faces the same gate.
5. **Approval for side effects** - the human sees a redacted preview and the
   exact action before it happens.
6. **Memory writes filtered** - content sourced from web pages is not stored
   as memory; secret patterns are rejected.
7. **Output constraints** - structured outputs are parsed and validated; free
   text cannot trigger a tool call.
8. **No secrets in context** - the model never sees provider keys, OAuth
   tokens or approval tokens.

Residual risk: an injected instruction may still influence the *content* of a
response or a proposed plan. The controls limit it to proposals that require
human approval for anything sensitive.

M3 implementation notes:

- `<user_memory>` and `<current_message>` blocks are sanitized so untrusted
  text cannot close them, and memory is injected into the user turn - never
  into the system instructions.
- The Chief has no tool access in M3. Injected instructions can influence
  prose only, not actions.
- Auto-captured memory is a proposal validated by deterministic policy:
  secrets, duplicates, non-durable kinds and oversized content are rejected;
  provenance (`source_message_id`) is required.
- Provider errors discard raw provider bodies; the usage ledger stores no
  prompts or completions.
- Streaming persists the assistant message only after a complete generation.

## 8. Input validation and output handling

- All API input validated with Pydantic; unknown fields rejected.
- Tool input validated against the registry JSON Schema at the gateway,
  independently of any agent-side validation.
- Ids are UUIDs and always scoped by the authenticated user; no "trust the
  path parameter" logic.
- SQL uses parameterized queries or the Supabase client; no string-built SQL.
- Android renders server text as plain text/limited Markdown, never executes
  it; deep links are allowlisted.

## 9. Rate limiting, quotas and timeouts

| Layer | Control |
|---|---|
| API | Per-user request rate limit + body size limit |
| LLM | Daily budget per user, token caps per request, provider fallback |
| Tools | Per-tool per-user limits (see tool registry) |
| Workflows | Max steps, max attempts, wall-clock deadline, max concurrent executions per user |
| Android | Debounced voice/text sends; no unbounded retry loops |

Exceeding a limit produces a typed error with a retry hint, never a silent
drop or an unbounded wait.

## 10. Audit logging

Recorded in `tool_audit_logs` (append-only) and structured service logs:

- who (user id), what (tool + version), when, outcome, duration;
- ids linking workflow/task/approval;
- redacted inputs/outputs (never secrets or full email bodies by default).

Clients can read their own audit rows; no application role can update or
delete them. Append-only behavior is enforced by privileges
(`REVOKE UPDATE, DELETE` from `authenticated` and `service_role`) **and** a
guard trigger that raises on UPDATE/DELETE, so even a role with a stale grant
cannot rewrite history. Only a database-owner credential could disable it, and
no application holds one. Retention is documented in the database design.
Access to production logs is limited to operators.

## 11. Memory privacy and deletion

- Memories are user-scoped by RLS and repository filters.
- Secret-like content is rejected by the memory policy on both the automatic
  (Chief proposal) and manual (API) paths.
- The Memory agent only writes durable, non-secret facts; secret-like content
  is rejected.
- Users can list, correct and delete memories from the Memory centre. Deletion
  is immediate from the user's perspective (soft delete, excluded from all
  retrieval), hard-purged after 30 days.
- Deleting a memory is a T2 tool action and is audited (tombstone without
  content).
- Account deletion cascades via `auth.users`; an export is offered first.
- Memory is never used across users or accounts.

## 12. Transport and platform

- TLS everywhere; cleartext traffic disabled in Android network config.
- Android `android:allowBackup="false"` for auth material; exported
  activities/services minimized; runtime permissions requested in context.
- FCM payloads contain opaque ids and a type only - no tokens, titles, bodies,
  memory or conversation content. The app fetches the authoritative
  notification from FastAPI before displaying it.
- FCM service-account credentials are server-only; Android holds only
  `google-services.json` (public project config).
- Google OAuth tokens are AES-256-GCM encrypted at rest with a server-only key,
  never returned by the API and never logged. The OAuth callback is protected
  by a hashed, single-use, expiring state bound to the user who started it.
- Calendar/email tools are JWT-scoped; `email.send` and `calendar.cancel` are
  SENSITIVE and require a single-use approval bound to the argument hash.
- Email bodies are not stored by BLITZ; attachment handling exposes metadata
  only.
- Proactive suggestions are informational: they can never send, cancel or
  purchase. Each carries an auditable reason, is deduplicated and respects
  master/category switches, quiet hours and a daily cap. A user can disable
  them entirely; a stored suggestion cannot become an instruction.
- Multi-agent runs: the agent graph is server-controlled and fixed; agents
  cannot delegate to themselves or add agents. Tool proposals are allowlisted
  per role and execute only through the ToolGateway (permission, audit, rate
  limit); non-read-only actions are refused and must use the workflow approval
  path. Agent output is validated structured data, never authorization.
- Long-running projects: every project, milestone, task and event query is
  owner-scoped from the JWT. The tick uses a fenced lease; tasks can start only
  agent runs (never arbitrary tools). Project completion requires an explicit
  user verification with written criteria and a note; the system never claims
  completion on its own.
- M16 hardening: rate limits can be PostgreSQL-backed (atomic upsert, correct
  across instances); export and account deletion are JWT-scoped; the export
  selects explicit safe columns (no tokens); account deletion requires the
  literal `DELETE`, removes integration credentials and delegates auth-user
  deletion to the server-only Supabase admin API. Privacy lifecycle and
  retention are documented in `docs/privacy.md`.
- A registration token belongs to one device row; token rotation detaches it
  from stale rows so another account cannot receive the push.
- Push acceptance is never treated as user read; `notifications.read_at` only
  changes through authenticated user APIs.
- No always-listening microphone. Voice capture is an explicit, visible
  session; microphone permission is requested only when used.
- Exact-alarm permission is respected; the app explains the fallback rather
  than silently failing.

## 13. Security testing

- RLS isolation tests (two users, anon, service role) in CI.
- Privilege tests: `authenticated` and `service_role` cannot UPDATE or DELETE
  audit rows; `anon` has no access.
- Cross-user access tests for every service-role repository once the API
  touches user data (M2+): user A's JWT must never read or mutate B's rows.
- Tool gateway tests: permission matrix, approval binding, replay, timeout,
  cancellation.
- Approval tests: single-use consumption, input-hash mismatch, expiry,
  restart durability (state reloaded from the database).
- Tool gateway (M4A): permission matrix, revoked/expired grants, disabled
  tools, timeout, durable rate limit, idempotent replay, cross-user scoping,
  append-only audit, argument redaction and normalized executor failures.
- Prompt-injection fixtures: a malicious page/tool output must not cause a
  tool call outside the allowlist in agent tests.
- Auth tests: expired/invalid/forged JWTs, wrong audience.
- Provider tests (M3): HTTP status classification, malformed bodies, timeouts,
  bounded retry/fallback, no fallback after streamed text, cooldown.
- Chat tests (M3): cross-user conversation access, memory isolation in the
  assembled context, delimiter injection, user-id-in-body rejection, quota
  enforcement, provider failure without false assistant output, disconnect
  without persistence, log redaction.
- Dependency and secret scanning once CI exists.
- A manual pre-beta security review checklist before any public release.

## 14. Incident response (development stage)

1. Disable the affected integration or tool via `tool_permissions`/registry
   feature flag.
2. Rotate provider keys, dispatch secret and, if needed, the service-role key.
3. Preserve audit logs; do not edit them.
4. Notify affected users through the app/email as required.
5. Write a post-mortem with a concrete fix and a test that reproduces it.

## 15. PR security checklist

- [ ] New table? RLS enabled, policies explicit, isolation test added.
- [ ] New tool? Tier justified, schema validated, audit redaction, rate limit.
- [ ] New agent output? Pydantic model and rejection path tested.
- [ ] New secret? Server-only, added to `.env.example` as a placeholder.
- [ ] New untrusted content path? Labeled, never instructs, tested.
- [ ] Logs: no prompts, tokens or personal content beyond necessity.
