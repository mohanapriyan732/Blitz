# BLITZ Architecture

Status: Phase 0 (foundation) - approved design, no implementation yet.
Audience: engineers building BLITZ; reviewers evaluating the design.

Related documents:

- [Database design](./database-design.md)
- [Agent specifications](./agent-specifications.md)
- [Tool registry](./tool-registry.md)
- [Security model](./security-model.md)
- [Execution engine](./execution-engine.md)
- [Development roadmap](./development-roadmap.md)

---

## 1. Product summary

BLITZ is an Android-first personal autonomous assistant backed by a cloud
"brain". It accepts voice and text, remembers user context, plans multi-step
work, coordinates specialized agents, calls authorized tools, and keeps
executing eligible cloud work after the Android app is closed.

The design prioritizes reliability, security and maintainability over
demo-friendly shortcuts. In particular:

- PostgreSQL is the source of truth for schedules and workflow state.
- No behavior depends on an in-memory timer or an always-running free host.
- Device actions are only reported as complete after Android confirms them.
- Sensitive actions require a human approval that no AI agent can grant.

## 2. Goals and non-goals

### Goals

- Natural voice/text interaction on Android with a cloud agent backend.
- Durable, resumable, multi-step autonomous workflows with retries.
- Timezone-aware one-time and recurring schedules.
- Long-term user memory with access and deletion controls.
- Strict per-user isolation, audited tool use, and human approval gates.
- A modular provider layer so Gemini/Groq can be swapped without touching
  agent business logic.
- Deployable on free tiers during development, without pretending the free
  tiers are reliable or unlimited.

### Non-goals (for now)

- Always-listening microphone capture. Android requires a visible foreground
  service for microphone use; BLITZ only listens during an explicit voice
  session.
- Arbitrary code execution or unrestricted device control.
- Multi-tenant organization features (BLITZ is personal-first).
- Multi-device synchronization beyond shared user-scoped data (future).
- Self-hosted infrastructure. Supabase is the managed platform.

## 3. System context

```mermaid
flowchart LR
    subgraph Android
        UI[Compose UI]
        STT[SpeechRecognizer]
        TTS[TextToSpeech]
        LOCAL[Local device tools<br/>alarms, timers, reminders]
        ROOM[(Room cache)]
        FCMc[FCM service]
    end

    subgraph Cloud
        AUTH[Supabase Auth]
        API[FastAPI Orchestrator]
        AGENTS[LangGraph Agent Runtime]
        DB[(Supabase PostgreSQL)]
        CRON[Supabase Cron / pg_cron]
        EDGE[Supabase Edge Functions]
        FCMs[Firebase Cloud Messaging]
        LLM[AI Provider Abstraction<br/>Gemini / Groq]
    end

    UI -->|JWT over HTTPS| AUTH
    UI -->|REST| API
    UI --> ROOM
    STT --> UI
    UI --> TTS
    API --> AGENTS
    AGENTS --> LLM
    AGENTS --> DB
    API --> DB
    CRON -->|claim due jobs| DB
    CRON -->|dispatch| EDGE
    EDGE --> API
    EDGE --> DB
    API --> FCMs
    FCMs --> FCMc
    FCMc --> LOCAL
    FCMc --> ROOM
```

### Components

| Component | Technology | Responsibility |
|---|---|---|
| Android app | Kotlin, Jetpack Compose | Voice/text UI, local device actions, offline cache, push handling |
| Cloud API | Python, FastAPI | Authenticated user APIs, agent invocation, tool gateway |
| Agent runtime | LangGraph (planned); typed service pipeline in M3 | Structured routing and multi-agent orchestration |
| Database | Supabase PostgreSQL | Users, conversations, memory, automations, jobs, executions, audit |
| Auth | Supabase Auth | User identity, JWT issuance, OAuth for integrations |
| Scheduler | Supabase Cron (pg_cron) + SQL functions | Claim due jobs atomically and dispatch bounded steps |
| Dispatch | Supabase Edge Functions (TypeScript) | Trusted server-side glue between cron and the API |
| Push | Firebase Cloud Messaging | Wake the device, deliver approval/result notifications |
| Storage | Supabase Storage | Optional attachments/exports, per-user prefixes |
| AI providers | Gemini, Groq behind `LLMProvider` | Language, planning, extraction, summaries |

## 4. Deployment architecture (free tier first)

```mermaid
flowchart TB
    subgraph Client
        AND[Android app<br/>internal testing build]
    end

    subgraph Supabase Free Project
        SA[Auth]
        PG[(PostgreSQL + pg_cron + pg_net)]
        EF[Edge Functions]
        ST[Storage]
    end

    subgraph Free Web Host
        FA[FastAPI + LangGraph<br/>stateless, cold-start tolerant]
    end

    subgraph Free AI Providers
        GEM[Gemini API]
        GROQ[Groq API]
    end

    FCM[Firebase Cloud Messaging]

    AND --> SA
    AND --> PG
    AND --> FA
    PG --> EF
    EF --> FA
    FA --> PG
    FA --> GEM
    FA --> GROQ
    FA --> FCM
    FCM --> AND
```

Key properties:

- The FastAPI process is **stateless**. Any instance may execute any step;
  state lives in PostgreSQL. This is what makes free-tier cold starts and
  restarts survivable.
- **The scheduler is in the database.** `pg_cron` fires every minute, a SQL
  function claims due jobs with `FOR UPDATE SKIP LOCKED`, and `pg_net`
  dispatches them. A sleeping web host cannot stall the queue; work waits and
  is retried.
- Edge Functions are short-lived glue, not workflow hosts. They verify the
  internal secret, call one bounded step, and return.
- Android is a **thin, untrusted client**: it holds only the anon key and the
  user's session. It never holds service-role keys or provider keys.

See [development-roadmap.md](./development-roadmap.md) for free-tier limits
and their mitigations.

## 5. Runtime flows

### 5.1 Chat turn (voice or text)

```mermaid
sequenceDiagram
    participant U as User (Android)
    participant A as Android app
    participant F as FastAPI
    participant G as LangGraph agents
    participant P as LLM provider
    participant D as PostgreSQL

    U->>A: speaks or types
    A->>A: SpeechRecognizer -> text (voice)
    A->>F: POST /v1/conversations/{id}/messages (JWT)
    F->>F: verify JWT, rate limit, load context
    F->>G: invoke with BlitzState
    G->>P: structured calls (routed provider)
    P-->>G: validated outputs
    G->>D: persist messages, memory, tools, audit
    G-->>F: final response + state patch
    F-->>A: assistant message
    A->>A: TextToSpeech (voice mode)
    A-->>U: text + spoken response
```

Long-running work is **not** kept inside the HTTP request. If the request
needs more than a bounded budget, the Chief creates an automation/workflow and
the API returns "scheduled", with progress delivered by push notification.

### 5.2 Scheduled / autonomous workflow

```mermaid
sequenceDiagram
    participant C as pg_cron
    participant DB as PostgreSQL
    participant E as Edge Function
    participant F as FastAPI worker
    participant G as Agents
    participant N as FCM
    participant A as Android

    C->>E: every minute: pg_net POST scheduler-tick
    E->>DB: claim_due_jobs(batch) - FOR UPDATE SKIP LOCKED
    DB-->>E: claimed jobs (leases set)
    E->>F: POST /internal/execute-step (signed secret)
    F->>DB: load execution checkpoint (locked)
    F->>G: run exactly one bounded step
    G->>DB: tools, audit, memory, provider usage
    F->>DB: save checkpoint, schedule next step or finish
    F->>N: notify on terminal / approval-needed
    N->>A: data message
    A->>A: perform device action if requested
    A->>F: POST /v1/device-commands/{id}/ack
    F->>DB: record confirmed result
```

If the Edge Function call or the API is unavailable, the job lease expires
and a recovery function requeues it with exponential backoff. No work is lost
silently.

### 5.3 Device action (alarm, timer, reminder)

1. Cloud decides a device action is needed and writes a `device_commands` row.
2. FCM data message wakes the app (or the app polls on next foreground).
3. Android checks permission (`SCHEDULE_EXACT_ALARM`, `POST_NOTIFICATIONS`),
   schedules via `AlarmManager`/`WorkManager`, and confirms with the OS result.
4. Android acknowledges to the API with the command id and a result payload.
5. Cloud marks the command `succeeded` or `failed`; the workflow continues
   accordingly. The cloud never reports success before the acknowledgement.

Offline: the Android app can create local alarms/reminders directly from Room
and sync later. Cloud-requested device commands expire (`expires_at`) and fail
cleanly if the device is unreachable.

Local scheduling itself (recurrence, account isolation, missed handling) is
documented in `docs/local-scheduling.md`.

### 5.5 Push notification delivery (M9)

```
Cloud event -> NotificationService -> notifications row (source of truth)
            -> notification_deliveries outbox (one row per active device)
            -> signed /internal/push/tick (invoked by the scheduler Edge Function)
            -> FCM HTTP v1 (data-only: notification id, type, version)
            -> Android FirebaseMessagingService
            -> WorkManager fetch of the authoritative notification
            -> NotificationManager -> tap -> validated deep link
```

The outbox is the only delivery state; there is no in-memory worker. Claims use
`FOR UPDATE SKIP LOCKED` with a lease, retries use exponential backoff and
bounded attempts, and permanent provider errors clear the device token.
Preferences are checked when enqueueing and again before sending. A push
failure can never fail a workflow: notification creation commits first and the
push enqueue/attempt is best-effort.

Deep links (`blitz://notification/{id}`, `blitz://approval/{id}`,
`blitz://workflow/{id}`, `blitz://notifications`) carry no authority. The app
validates the shape, preserves the destination while signed out, fetches the
resource through the JWT-scoped API after sign-in, and falls back to the
notification centre for missing/unauthorized resources.

### 5.6 Google integrations (M10)

```
Android -> POST /v1/integrations/google/authorize (JWT)
        -> browser -> Google consent
        -> GET /v1/integrations/google/callback?code&state (no JWT)
           -> consume hashed single-use state (owner)
           -> exchange code, read account identity
           -> store integration + AES-GCM-encrypted tokens
        -> blitz://integrations -> Android refreshes status

Tool call -> ToolGateway -> permission/approval -> executor
          -> IntegrationService.access_token (refresh if needed)
          -> Google Calendar / Gmail REST
```

The LLM can only call registered tools with typed arguments. Sending mail and
cancelling events are SENSITIVE tier: the gateway requires a single-use
approval bound to the exact argument hash. Integration tokens never leave the
server; Android only sees connection status and the account email.

### 5.7 Planning (M11)

```
Android -> POST /v1/plans/preview -> one LLM call -> validated plan
        -> plan_drafts row (ready | needs_clarification)
        -> optional POST /clarify -> one additional LLM call
        -> POST /execute -> WorkflowService revalidates (no LLM)
        -> durable workflow/execution -> worker -> ToolGateway
```

Risk is computed server-side from tool definitions; approvals are identified
per step. The planner never executes, and an executed plan is claimed
atomically so concurrent confirmations cannot create two executions.

### 5.8 Proactive suggestions (M12)

```
scheduler Edge Function -> signed POST /internal/proactive/tick
  -> bounded batch of users with a stale last_run_at
  -> grounded sources: approvals, workflows, goal/project memories,
     automations, calendar (only if connected)
  -> dedupe by stable key -> proactive_suggestions (reason recorded)
  -> notification (respecting category, quiet hours, daily cap)
  -> M9 push outbox -> Android
```

Suggestions are informational only. They never send email, cancel events or
change consequential state; the user decides what to do next. Generation
failures (including calendar provider errors) are isolated per source/user.

### 5.9 Multi-agent orchestration (M13)

```
Android/API -> POST /v1/agents/runs -> agent_runs (graph, checkpoint, budget)
Edge tick -> signed /internal/agents/tick
  -> claim one run (fenced lease)
  -> one LLM call for the next role (planning/research/analysis/verification)
  -> validate typed output (no graph control)
  -> allowlisted read-only tool calls via ToolGateway
  -> persist agent_step + checkpoint, release lease
  -> repeat ticks until completed / waiting_user / failed / cancelled
```

Agents cannot execute tools directly, add agents or change the graph. External
actions that need approval stay in the durable workflow path. A run survives
process restarts because the checkpoint is in PostgreSQL.

### 5.10 Long-running projects (M14)

```
API -> projects / milestones / tasks / events (PostgreSQL)
Edge tick -> signed /internal/projects/tick
  -> claim project (fenced lease), bounded batch
  -> sync running agent-backed tasks
  -> dependency promotion / blocking, approval gates
  -> start at most one eligible agent task
  -> persist checkpoint + event, release lease
User -> approve / complete / retry / pause / resume / cancel / verify
```

Project state survives restarts; progress is bounded and never runs in an
in-memory worker. Agent-backed tasks reuse M13 runs, which in turn use the M4A
gateway. Verification is explicit and records the user's note.

### 5.11 Voice (M15)

Android-only: push-to-talk recognition (never always-on) feeds the same text
message pipeline, while SSE reply text is chunked into sentences for queued TTS.
Barge-in stops speech when listening starts. Locale and rate are user settings.
Recognition may be on-device or the device speech service; the UI states which
is known. Voice failures never block text chat.

### 5.4 Conversation engine (M3)

The implemented path is a typed service pipeline, not yet a multi-agent graph:

```mermaid
sequenceDiagram
    participant A as Android
    participant F as FastAPI
    participant D as PostgreSQL
    participant C as Chief
    participant P as Provider router
    participant G as Gemini / Groq

    A->>F: POST /v1/conversations/{id}/chat[/stream]
    F->>F: verify JWT
    F->>D: conversation ownership
    F->>D: persist user message (idempotent)
    F->>D: quota check (provider_usage)
    F->>D: recent history + keyword memories
    F->>C: assembled context
    C->>P: one LLM request
    P->>G: generate (fallback bounded)
    G-->>P: text + usage
    P-->>C: response
    C-->>F: structured answer
    F->>D: persist assistant reply + usage
    F-->>A: JSON, or SSE start/delta/done
```

- Memory retrieval is one indexed full-text query per turn (no AI call);
  embeddings are not used yet. M8 ranks by relevance, importance, confidence
  and recency, deduplicates, caps the memory block by characters, and updates
  `last_accessed_at`. Only the owner's non-deleted, non-archived rows are
  eligible.
- Extraction is bounded: at most one candidate per reply, proposed in the
  Chief's existing structured output (no extra provider call), re-validated by
  `MemoryService`, checked against the user's extraction preference,
  duplicates, explicit conflicts and sensitive-data patterns, then persisted
  through the repository. Failure never fails the chat.
- The Chief has no tools and cannot claim an action happened.
- Streaming is real provider streaming exposed as SSE
  (`start → delta* → done | error`). The assistant message is persisted only
  after the stream completes; a replayed `client_message_id` returns the
  stored reply without another LLM call.
- LangGraph arrives with the multi-node graph (M4+); see decision A11.

## 6. Trust boundaries

1. **Android client** - untrusted. All input is validated server-side; RLS
   limits what a stolen session can read/write.
2. **Cloud API** - trusted server. Holds service-role and provider secrets.
   Authenticates users with Supabase JWTs and internal callers with an HMAC
   secret.
3. **Agent runtime** - semi-trusted. It can propose actions but cannot
   approve them, cannot bypass the tool registry, and its outputs are
   schema-validated.
4. **AI providers** - external, untrusted text sources. Their output is data,
   never instructions. Provider secrets stay server-side.
5. **Research content / web pages** - untrusted. Wrapped and labeled before
   reaching an agent; can never directly trigger a tool.
6. **Database** - authoritative state. RLS is the isolation boundary; the
   service role is used only by cloud components.

## 7. Key architectural decisions

| # | Decision | Rationale | Consequences |
|---|---|---|---|
| A1 | Supabase as the managed backend platform | Free tier, Postgres + Auth + Cron + Edge Functions in one place, RLS | Vendor coupling; free-tier quotas must be respected |
| A2 | FastAPI + LangGraph for the agent brain | Typed Python contracts, graph orchestration, local dev | A second deployment target besides Supabase |
| A3 | Database-backed scheduler, not an always-on timer | Free hosts sleep; jobs must survive restarts | Slightly higher SQL complexity; strong durability |
| A4 | Stateless, bounded step execution with checkpoints | Edge/API invocations are time-limited and can die | Every step must be idempotent and resumable |
| A5 | Provider abstraction (`LLMProvider`) | Switch Gemini/Groq without touching agents; survive rate limits | One more interface layer; must track usage |
| A6 | Android as a thin, untrusted client | Secrets and policy belong server-side | Device tools still require Android-side execution and ack |
| A7 | Human approval only, never agent approval | An agent must not authorize its own sensitive action | Sensitive actions pause workflows until the user decides |
| A8 | Append-only audit of tool use | Accountability and debugging | Storage growth; retention policy needed |
| A9 | UTC timestamps + IANA timezone per user | Correct scheduling across DST and devices | Timezone conversion concentrated in scheduler code |
| A10 | Monorepo | Shared contracts, one review surface, atomic changes | Needs path-scoped CI later |
| A11 | Introduce LangGraph only when multiple agent nodes exist | One agent in M3 needs no graph framework; fewer dependencies to secure | The graph design remains the target; M3 ships a typed service pipeline that the graph will call |

## 8. Monorepo layout

```
Blitz/
├── android/            Kotlin / Jetpack Compose application
├── cloud/
│   ├── api/            FastAPI service (auth, user APIs, tool gateway)
│   └── agents/         LangGraph graphs, agents, provider abstraction
├── supabase/
│   ├── migrations/     Versioned SQL schema, RLS policies, functions
│   └── functions/      TypeScript Edge Functions (dispatch, webhooks)
├── shared/
│   └── contracts/      Cross-service contracts (OpenAPI, JSON Schema, tool specs)
├── docs/               Architecture and design documents
├── .env.example        Documented environment template
└── README.md
```

Rules:

- `cloud/agents` must not import Supabase client code directly; it receives
  repositories through dependency injection so it stays testable.
- `shared/contracts` is the single source for tool input/output schemas; both
  Python and Android validate against the same definitions.
- `supabase/migrations` is the only place schema changes live. No ad-hoc SQL
  against production.

## 9. Cross-cutting concerns

- **Configuration**: 12-factor style environment variables; see `.env.example`.
  Secrets never enter source control or Android builds.
- **Logging**: structured JSON logs with `request_id`, `user_id` (hashed where
  appropriate), `workflow_execution_id`, `task_execution_id`. Prompt text and
  secrets are not logged.
- **Errors**: typed error taxonomy shared across API and agents; transient vs
  permanent classification drives retries.
- **Testing**: unit tests for agents with fake providers; SQL tests for RLS;
  execution-engine tests with a fake clock and fake dispatcher; Android UI
  tests later.
- **Observability**: audit tables plus counters for queue depth, retries,
  provider usage and dead-lettered executions.

## 10. What this phase deliberately does not include

No Gradle build, no Python package, no Edge Function, no migration is
implemented in Phase 0. The repository contains the design and the directory
contract; each milestone in the roadmap adds working, tested code instead of
placeholders.
