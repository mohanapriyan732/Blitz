# BLITZ

BLITZ is an Android-first personal autonomous AI assistant: voice and text
conversation, long-term memory, multi-agent planning, and durable scheduled
workflows that keep running in the cloud after the app is closed.

This repository is at **Phase 0 - architecture and project initialization**.
It currently contains design documents and the monorepo contract. No
application code has been implemented yet, and nothing here claims to work
that has not been built.

## Principles

- Reliable, resumable execution over demos.
- Security and per-user isolation by default.
- PostgreSQL as the source of truth for schedules and workflow state.
- Thin Android client; secrets and policy stay server-side.
- Human approval for sensitive actions - agents never approve themselves.
- Free-tier-first deployment, with explicit budgets and limits.

## Repository layout

```
Blitz/
├── android/            Kotlin / Jetpack Compose app (planned)
├── cloud/
│   ├── api/            FastAPI service (planned)
│   └── agents/         LangGraph agents + provider abstraction (planned)
├── supabase/
│   ├── migrations/     Versioned SQL schema, RLS, functions (planned)
│   └── functions/      TypeScript Edge Functions (planned)
├── shared/
│   └── contracts/      Cross-service schemas and tool contracts (planned)
├── docs/               Architecture and design documents
├── .env.example        Environment template with secret classification
└── README.md
```

## Documentation

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | System context, components, runtime flows, decisions, deployment |
| [docs/database-design.md](docs/database-design.md) | Full schema, RLS strategy, retention, migration rules |
| [docs/agent-specifications.md](docs/agent-specifications.md) | Agent roles, shared state, interfaces, routing, provider abstraction |
| [docs/tool-registry.md](docs/tool-registry.md) | Tool contracts, permission tiers, initial catalog, gateway |
| [docs/security-model.md](docs/security-model.md) | Threat model, auth, secrets, prompt injection, audit, privacy |
| [docs/execution-engine.md](docs/execution-engine.md) | Durable scheduling, claims, checkpoints, retries, recovery |
| [docs/api.md](docs/api.md) | HTTP API reference: auth, errors, pagination, endpoints |
| [docs/backend-data-access.md](docs/backend-data-access.md) | Connection lifecycle, ownership rules, repositories, transactions |
| [docs/development.md](docs/development.md) | Local setup, tests, CI and deployment instructions |
| [docs/development-roadmap.md](docs/development-roadmap.md) | Milestones M0-M8, free-tier strategy, risks, open decisions |

## Status

| Area | Status |
|---|---|
| Architecture and design docs | Done (Phase 0) |
| Database core schema + RLS | Done for profiles/devices/conversations/messages/memories (M1) |
| FastAPI data layer | Async pool, repositories, 5 resource APIs, 74 tests (M2) |
| AI conversation engine | Chief agent, Gemini/Groq providers, memory retrieval, SSE chat (M3) |
| Memory management | Categories, extraction policy, correction-aware retrieval, archive/delete/preferences API and Android centre (M8) |
| Secure tool gateway | Registry, permissions, durable execution records, append-only audit, 3 read-only tools (M4A) |
| Durable workflow engine | Planner, state machines, fenced worker, recovery, approvals (M4B) |
| Scheduling and cloud automation | Automations, HMAC dispatch, notifications, device command contract (M4C) |
| Android app | Compose client, auth, chat/SSE, voice, activity, approvals, notifications, device commands (M5) |
| Local actions | Deterministic local intents, Room schedules, AlarmManager, recurring alarms/reminders, account isolation, boot recovery (M6/M7) |
| Full multi-agent graph | Not started (later milestone) |
| Durable execution engine | Not started (M4) |
| Android app | Not started (M5) |
| Integrations and approvals UI | Not started (M6) |
| Hardening / beta | Not started (M7-M8) |

## Environment requirements (by milestone)

- **M1-M4 (cloud)**: Python 3.12+, Node.js for the Supabase CLI, Git.
  Docker is needed only for the local Supabase stack; the API test suite runs
  its own PostgreSQL via pgserver.
- **M5 (Android)**: JDK 17+, Android Studio with a recent Android SDK.

The initialization machine has Git 2.52, Python 3.12 and Node 26, but no
Docker, only Java 8 and no Android SDK - see the roadmap's environment audit.

## Configuration

Copy `.env.example` to `.env` and fill in values. `.env` is gitignored. The
template marks every variable as public (safe for Android) or server-only.
Never place service-role keys, AI provider keys or OAuth secrets in the
Android app or in source control.

## Next step

M4C is complete. The next milestone awaits review - see
`docs/development-roadmap.md`.
