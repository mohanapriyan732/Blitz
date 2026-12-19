# BLITZ Development Roadmap

Status: M6 complete (local intelligence and Android actions). Awaiting review before M7.
Related: [Architecture](./architecture.md) · [Execution engine](./execution-engine.md)

---

## 1. Guiding principles

- Ship a thin, real vertical slice before breadth: one conversation, one
  scheduled reminder, one approval, end to end.
- Every milestone produces working, tested software - no placeholder screens
  or simulated agent behavior.
- Free tiers are **budgets**, not guarantees. Every external resource has a
  quota, a fallback and a hard cap.
- Security and RLS tests are part of the milestone that introduces the table,
  not a later cleanup.
- The Android app is never the source of truth for cloud state.

## 2. Milestones

### M0 - Foundations (current)

Deliverables:

- Monorepo skeleton (`android/`, `cloud/`, `supabase/`, `shared/`, `docs/`).
- Architecture, database, agent, tool, security, execution and roadmap
  documents.
- `.gitignore`, `.env.example`, Git initialization.
- Environment audit recorded (see §6).

Exit criteria:

- Documents are internally consistent (table/status/tool names match across
  files).
- Repository structure is reviewable and contains no fake implementations.

### M1 - Database and platform bootstrap

Deliverables:

- Supabase project + CLI config; `supabase db reset` reproduces the schema.
- First migrations: `profiles`, `devices`, `conversations`, `messages`,
  `memories` (+ pgvector), helper functions, `set_updated_at`,
  `handle_new_user`.
- RLS policies + automated isolation tests (two users, anon, service role).
- Auth configuration (email OTP/magic link first).
- FastAPI project skeleton with linting, typing, test runner and CI workflow
  (GitHub Actions: Python tests + SQL/RLS tests).

Exit criteria:

- A fresh checkout can reset the DB and run all tests.
- RLS tests prove cross-user reads/writes fail.
- No service-role key is present in any client artifact.

### M2 - Conversation core and provider abstraction

Deliverables:

- FastAPI endpoints: conversations/messages CRUD, message send, pagination.
- Supabase JWT verification middleware.
- `LLMProvider` interface, Gemini and Groq adapters, `ProviderRouter`,
  `provider_usage` recording, fake provider for tests.
- Chief agent: direct route only (chat/simple questions), structured
  classification, final response.
- Rate limiting and request budgets; structured logging.
- Conversations/messages persisted; assistant replies stored.

Exit criteria:

- A text chat turn works end to end locally with a real provider key, and in
  CI with the fake provider.
- Provider failure falls back or fails cleanly; no key appears in logs.
- Budget exhaustion returns a typed error.

### M3 - Agent graph and tool gateway

Deliverables:

- LangGraph graph: Chief routing, Memory read, Research (bounded), Planner,
  Auditor (deterministic checks first), Executor.
- Memory agent with `memory.search` / `memory.upsert`, pgvector embeddings,
  deduplication and secret rejection.
- Tool registry loader + gateway: schema validation, permission check,
  idempotency claim, audit logging.
- T0/T1 cloud tools (`web.search`, `web.fetch`, `memory.*`), plus the
  deterministic plan validator. Automation tools arrive with M4.

Exit criteria:

- Golden-path tests per route, asserting the number of agent calls is minimal.
- Injection fixtures cannot make an agent call a disallowed tool.
- Tool gateway tests cover denied, replayed, invalid and timed-out calls.

### M4 - Durable execution engine

Deliverables:

- Migrations: `automations`, `automation_steps`, `scheduled_jobs`,
  `workflow_executions`, `task_executions`, `device_commands`,
  `approval_requests`, `notifications`.
- SQL functions: `claim_due_jobs`, `requeue_expired_claims`,
  `materialize_next_occurrence`, purge jobs; pg_cron wiring.
- Edge Functions: `scheduler-tick` (claim + dispatch), internal HMAC auth.
- FastAPI `/internal/execute-step`: lease, checkpoint, retry, terminal
  handling, chaining cap.
- Retry/backoff, dead letter, cancellation, pause/resume.
- Approval request flow (create, decide, redeem) and notification rows.
- Execution-engine test suite with a fake clock, fake dispatcher and injected
  crashes.

Exit criteria:

- A scheduled reminder fires after the API is restarted mid-workflow.
- A transient tool failure retries with backoff and eventually succeeds.
- A permanent failure dead-letters once and notifies exactly once.
- Killing a worker mid-step never produces a duplicate external effect in
  tests (idempotent tool).
- Approval pause/resume works and expiry fails cleanly.
- No in-memory timer is required for any test to pass.

### M5 - Android foundation

Deliverables:

- Gradle/Compose project (JDK 17+), dark graphite/cobalt design system,
  accessible components.
- Supabase auth, secure session storage, chat screen with streaming or
  incremental updates, voice input (`SpeechRecognizer`) and output
  (`TextToSpeech`) with visible session state.
- Room cache for conversations and pending actions; offline read + local
  alarm/reminder creation.
- FCM data-message handling, notification channels, deep links to approval
  and task screens.
- Device tools: `AlarmManager` exact-alarm handling with permission checks,
  timers, reminders, reboot receiver and rescheduling.
- Permission education screens (`RECORD_AUDIO`, `POST_NOTIFICATIONS`,
  `SCHEDULE_EXACT_ALARM`).

Exit criteria:

- Manual device checklist passes: create alarm online and offline, reboot
  restores it, permission denial degrades gracefully with a clear message.
- A cloud-scheduled device action is acknowledged and the workflow completes.
- No always-listening behavior; mic only during a visible session.

### M6 - Approvals, integrations and user surfaces

Deliverables:

- Approval UI (pending approvals), automation centre, task history, memory
  centre, integrations screen, settings/permissions.
- OAuth integration framework + Google Calendar (read first, then write),
  email send behind T2.
- Notification deep links and execution reports.
- Memory deletion controls (T2 audit path).

Exit criteria:

- A T2 action cannot run without a user approval and cannot be replayed.
- Denied/expired approvals are visible and explained.
- OAuth tokens live only in Vault; disconnect/revoke works.

### M7 - Hardening and operational readiness

Deliverables:

- Full rate limits and per-user budgets; provider circuit breakers.
- Observability: metrics queries, dead-letter review, structured log checks.
- Security pass: dependency scan, secret scan, prompt-injection suite, RLS
  review, threat-model checklist.
- Data export and account deletion flows; retention purges.
- Performance sanity: cold-start behavior, queue latency under load.
- Backup/export routine for the development stage.

Exit criteria:

- Security checklist signed off in writing.
- No known P0/P1 security issue.
- Recovery from a killed worker and a paused free project is demonstrated.

### M8 - Private beta and multi-device groundwork

Deliverables:

- Internal/closed testing distribution (APK or Play internal testing).
- Consent, privacy policy and data-handling disclosure.
- Usage feedback loop and issue triage.
- Design for multi-device sync (shared conversations, per-device commands,
  presence) - design only, no premature implementation.

Exit criteria:

- A small set of real users completes real tasks for two weeks without data
  loss or cross-user incidents.
- Known issues are documented with severity.

## 3. Free-tier budget and deployment strategy

Free-tier terms change frequently. The numbers below are approximate at
design time; **verify them at each provider before relying on them** and treat
them as hard budgets in code.

| Service | Free-tier reality (approx.) | BLITZ mitigation |
|---|---|---|
| Supabase Free project | ~500 MB DB, ~1 GB storage, limited egress and Edge Function invocations; project **pauses after inactivity** | Small payloads, retention purges, no media in DB, low function invocation count per job |
| Supabase Auth | Generous MAU allowance | Email OTP first |
| Supabase Cron + pg_net | Included | One tick per minute, light SQL, no long HTTP in the DB |
| FastAPI host (Render/Fly free) | Sleeps when idle, monthly hours cap, cold starts 30-60 s | Stateless API; DB scheduler never depends on it; retries/leases |
| Gemini API | Rate-limited free tier (RPM/TPM/RPD), terms of use for data | Budgets, provider fallback, small models for extraction |
| Groq API | Rate-limited free tier | Fallback provider, per-request caps |
| Firebase FCM | Free | Data messages only, no sensitive bodies |
| GitHub Actions | Limited minutes for private repos | Path-filtered CI, cache, public repo if allowed |
| Android distribution | APK sideload free; Play Console one-time fee; Play internal testing | Start with sideloaded builds during development |

Deployment topology (development stage):

```
Android (internal APK)
   -> Supabase (Auth, Postgres, Edge Functions, Cron, Storage)
   -> FastAPI on free web host (stateless, cold-start tolerant)
   -> Gemini / Groq free tiers
   -> FCM
```

Cost guardrails:

- Per-user daily AI budget, per-tool rate limits, max concurrent executions.
- No polling loops; cron tick + webhooks only.
- No embedding every message; only memory writes.
- Retention purges keep the database small.
- A single Supabase project for development; production later.

## 4. Testing and CI strategy

| Layer | Tool | When |
|---|---|---|
| Python unit/contract | pytest + pydantic fixtures | M1+ |
| SQL/RLS | pgTAP or SQL assertion scripts via Supabase CLI | M1+ |
| Execution engine | pytest with fake clock/dispatcher/crash injection | M4+ |
| Agent graph | pytest with `FakeLLMProvider` | M3+ |
| Android unit/UI | JUnit, Compose UI tests | M5+ |
| End-to-end smoke | manual checklist + scripted local run | M4+ |
| Security fixtures | injection corpus, auth bypass attempts | M3+ |

CI runs on every PR: lint, type check, Python tests, SQL reset + RLS tests
(path-filtered until Android exists). No live AI calls in CI.

## 5. Definition of done (per milestone)

- Code builds from a clean checkout.
- Tests for the milestone pass.
- RLS/security tests added for every new table or tool.
- Docs updated (this roadmap, relevant design docs, `.env.example`).
- No secrets committed; no fake success paths.
- A short demo path is reproducible by another engineer.

## 6. Environment audit (M0)

Observed on the initialization machine (Windows, `...\projects\Blitz`):

| Tool | Present | Version | Note |
|---|---|---|---|
| Git | yes | 2.52.0 | Repo initialized on `main` |
| Python | yes | 3.12.10 | Suitable for FastAPI |
| Node.js | yes | 26.13.0 | Suitable for edge functions tooling |
| Java | yes | **1.8 (J9)** | **Too old for Android Gradle Plugin; install JDK 17+** |
| Android SDK | not detected | - | Needed for M5 |
| Docker | not verified | - | Supabase local dev may need it |

No dependencies were installed during M0 (deliberately).

## 7. Risks and unresolved decisions

### Risks

1. **Free-tier pausing and cold starts** could delay autonomous work. Mitigated
   by the DB scheduler and retries; not eliminated. Acceptable for
   development, must be revisited for production.
2. **AI provider rate limits** could starve the agent. Mitigated by budgets,
   fallback and small models; still a capacity ceiling.
3. **Android background restrictions** (Doze, exact alarms, OEM battery
   managers) may delay device actions. The design never claims success early.
4. **OAuth verification** for Gmail/Calendar scopes can require Google review
   for public use; development with test users is possible first.
5. **Supabase vendor coupling** - RLS/SQL are portable, but Auth, Cron and
   Edge Functions are platform-specific. Accepted for now.
6. **No point-in-time recovery on free tier** - development data loss is
   possible; user exports mitigate.
7. **Prompt injection** remains a residual risk; layered controls reduce it,
   and T2 approval is the backstop.
8. **Speech recognition quality/availability** varies by device and language;
   text input is always available.

### Unresolved decisions

| # | Decision | Options | Needed by |
|---|---|---|---|
| D1 | FastAPI hosting | Render free, Fly.io, other | M2 |
| D2 | Web search backend | Tavily free tier, Brave, SearXNG | M3 |
| D3 | Embeddings provider | Gemini embeddings, local model, other | M3 |
| D4 | Android min SDK and JDK | minSdk 26/29/31; JDK 17 | M5 |
| D5 | Streaming chat transport | Supabase Realtime vs SSE from FastAPI | M2 |
| D6 | OAuth providers | Google first; others later | M6 |
| D7 | Push vs polling in the app | FCM data messages (chosen) vs Realtime | M5 |
| D8 | Multi-device semantics | shared conversation, per-device commands | M8 |
| D9 | Play distribution | sideload vs internal testing | M8 |
| D10 | Retention policy final values | security vs free-tier storage | M7 |

## 8. Recommended next milestone

Next: **M17** (pending review) - Windows desktop application.

M16 outcome: security/privacy/production hardening - PostgreSQL-backed
multi-instance rate limiter, extended ops metrics (push backlog, agents,
projects, approvals, proactive, provider failures), bounded owner-scoped data
export, explicit account-deletion lifecycle with integration credential removal
and server-only Auth admin deletion, migration-order guard, RLS coverage for the
new tables and privacy documentation. Verified by the full backend and Android
regression suites; real Supabase admin deletion and Google revocation remain
pending credentials.

M15 outcome: advanced voice on the local stack - explicit push-to-talk state
machine with barge-in/interrupt/cancel, streaming sentence-chunked TTS over SSE,
stop-speech and cancel-response controls, locale and speech-rate settings,
on-device preference with honest local-vs-device-service reporting, natural
turn-detection hints, truthful state indicators and failure isolation so text
chat keeps working. Verified with Android JVM tests; no device microphone or
TTS validation was possible.

M14 outcome: durable long-running projects - owner-scoped project/milestone/
task/event schema, persistent dependency graph, approval gates, agent-backed
tasks reusing M13 runs, fenced-lease bounded ticks, pause/resume/cancel, notes
as project memory, explicit criteria-based verification, Android project
management UI and no auto-completion claims. Verified with real-PostgreSQL
backend tests and Android JVM tests; no device validation was performed.

M13 outcome: durable multi-agent orchestration - fixed server-controlled
planning/research/analysis/verification graph, typed agent outputs, per-role
read-only tool allowlists executed only through the tool gateway, fenced leases,
checkpoints that survive restarts, bounded calls/tokens, clarification and
resume, cancellation, conflict escalation and owner-scoped APIs. Verified with
real-PostgreSQL backend tests (malicious output, delegation loops, concurrency,
budgets, tool refusal) and Android JVM regression tests; no real provider call
is required for the deterministic suite.

M12 outcome: proactive intelligence grounded in durable data - approvals,
workflow attention, goal/project follow-ups, upcoming automations and calendar
conflicts, with auditable reasons, stable-key deduplication, per-category and
master preferences, quiet hours, daily caps and isolated failures. Generation is
a bounded signed tick (no always-running worker) and reuses the notification and
push systems. Suggestions never execute actions. Verified with real-PostgreSQL
backend tests and Android JVM tests; no device or real FCM delivery was tested.

M11 outcome: advanced planning on the M4B engine - intent/constraint
extraction, current-time-aware prompts, bounded questions when essential
information is missing, persisted plan previews with a clarification
round-trip, server-computed risk and approval lists, atomic claim plus
confirm-to-execute with zero extra LLM calls, owner-scoped API and an Android
plan-preview screen. Verified by backend tests against real PostgreSQL and
Android JVM tests; no real provider call is required for execution.

M10 outcome: Google Calendar and Gmail integration foundation - OAuth with
single-use hashed state, AES-256-GCM token storage, refresh/revoke lifecycle,
provider abstraction, Calendar/Gmail REST clients, owner-scoped integration
API, nine typed tools through the existing registry/gateway (send and cancel
SENSITIVE with approvals), Android connection UI and deep-link return, and 420
backend tests (2 provider smoke tests skipped) plus 169 Android JVM tests.
Real Google OAuth/Calendar/Gmail calls were not tested (no credentials); the
provider HTTP layer is covered with a mocked transport and deterministic fakes.

M9 outcome: durable FCM push delivery on the M4C notification foundation -
per-device outbox, signed push tick, retry/backoff/dead-letter, invalid-token
cleanup, server-side notification preferences, device token rotation with
cross-account detachment, Android Firebase messaging with authoritative fetch,
validated deep links with signed-out preservation, and 384 backend tests
(2 provider smoke tests skipped) plus 164 Android JVM tests. Real FCM delivery
and device behavior were not tested (no Firebase credentials, emulator or
device); the fake FCM transport and mocked HTTP layer cover the logic
deterministically.

M8 outcome: intelligent memory management on the M3 foundation - categories
(goal/project), origin (explicit/inferred/user_corrected), archive and lifecycle
fields, per-user extraction preference, confidence-aware deduplicated retrieval
with a character budget, correction-aware extraction policy, full management
API and an Android Memory centre. Verified by 352 passing backend tests
(2 skipped provider smoke tests) against real PostgreSQL and 138 passing
Android JVM tests; no Supabase-hosted or device run was performed.

M6 outcome: deterministic local action parsing, Room-authoritative alarms,
timers and reminders (schema v4 with account ownership), AlarmManager driver
with exact-alarm fallback/permission recovery, boot/time-change/startup
reconciliation, local schedules UI and 60 passing JVM tests including a
Robolectric v1-to-v3 migration test.

M7 outcome: recurring alarms/reminders (daily, weekly weekdays, monthly with
skip policy), occurrence-level dedupe and truthful delivery outcomes,
single-active-owner account-switch policy, missed-schedule policy with one
aggregate notification, pause/resume UI, shared delivery/reconciliation lock,
schema v4 migration and 110 passing JVM/Robolectric tests. Full design in
`docs/local-scheduling.md`; no emulator or device was available for on-device
validation.

Deferred: emulator/physical-device verification, FCM, recurrence for local
alarms, cloud action routing and rebuild of the approval notifications UI.

M5 outcome: first functional Compose client with Supabase authentication,
Keystore-backed sessions, device registration, text + SSE chat, push-to-talk,
TTS, activity/approvals/notifications/settings screens, WorkManager command
polling, Room cache and 25 passing JVM tests.

Deferred: emulator/device instrumentation run, FCM, alarms/timers/reminders,
automation creation UI, memory centre and OAuth providers.

M4C outcome (scheduling and cloud automation):

- Durable automations with validated restricted recurrence, IANA timezone and
  explicit DST/misfire policies; one-time and recurring schedules.
- Atomic `FOR UPDATE SKIP LOCKED` claim, occurrence uniqueness, workflow cloning
  through the M4B execution system and bounded catch-up.
- Signed internal dispatch (HMAC-SHA256, timestamp, nonce, body digest, durable
  replay protection) replacing the static worker token; TypeScript Edge Function
  and Cron setup documentation.
- Durable in-app notifications with event de-duplication; cloud device-command
  contract with device-only acknowledgement.
- Operational metrics and conservative retention.

Deferred: FCM push delivery, deep links, approval notifications on Android,
and actual Supabase Cron/Edge Function execution testing.
