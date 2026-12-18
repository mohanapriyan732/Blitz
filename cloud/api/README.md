# Cloud API

FastAPI service - the trusted server boundary of BLITZ. Holds server-only
secrets (Supabase service role, AI provider keys) and never exposes them to
the Android client.

M3 adds the first real agent and provider layer:

```
app/
├── main.py            create_app() factory, lifespan, router wiring
├── config.py          Environment settings (JWT, database, providers, limits)
├── auth.py            Supabase JWT verification (JWKS, iss, aud, exp, sub)
├── db.py              asyncpg pool lifecycle, transactions, 503 degradation
├── deps.py            Shared FastAPI dependencies
├── errors.py          Typed errors + one error envelope
├── middleware.py      Request id/logging, body-size limit
├── rate_limit.py      RateLimiter protocol + in-memory fixed window
├── agents/
│   └── chief.py       Chief agent: structured intent/memory/response
├── tools/
│   ├── base.py        ToolDefinition, context, results, permission records
│   ├── errors.py      Normalized tool error taxonomy
│   ├── registry.py    Static registry (duplicates/prohibited rejected)
│   ├── permissions.py Permission evaluation (missing = deny)
│   ├── hashing.py     Canonical JSON argument hashing
│   ├── gateway.py     Execution lifecycle, idempotency, timeouts, records
│   ├── catalog.py     The only place built-in tools are registered
│   └── implementations/
│       ├── system.py        system.get_current_time
│       ├── memory.py        memory.search
│       └── conversation.py  conversation.get_summary
├── llm/
│   ├── base.py        LLMProvider protocol and request/response types
│   ├── errors.py      Provider error taxonomy
│   ├── gemini.py      Gemini httpx adapter
│   ├── groq.py        Groq httpx adapter
│   └── router.py      Bounded retry/fallback/cooldown, provider factory
├── services/
│   ├── context.py     History window, token budget, delimiters
│   ├── memory.py      Retrieval + selective, validated memory capture
│   └── chat.py        Conversation pipeline (JSON + SSE streaming)
├── workflows/
│   ├── state.py       Workflow/step/approval state machines
│   ├── errors.py      Error categories, retry policy, backoff
│   ├── planner.py     LLM plan proposal + strict validation
│   ├── service.py     Workflow lifecycle (start/pause/resume/cancel)
│   ├── approvals.py   Human approval decisions
│   └── worker.py      Durable claim/lease/execute/recover (one step per tick)
├── scheduling/
│   ├── recurrence.py  Validated schedule format + DST resolution
│   ├── service.py     Automation lifecycle + atomic dispatch
│   ├── ops.py         Operational counts
│   └── retention.py   Conservative retention pass
└── security/hmac.py   Signed internal dispatch (timestamp/nonce/digest)
├── contracts/         Typed request/response models
├── repositories/      SQL scoped by the verified user id
└── routers/           system, identity, devices, conversations, messages,
                       chat, memories, tools, workflows, approvals,
                       automations, notifications, device_commands, internal
```

Run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest          # starts a real PostgreSQL via pgserver
ruff check .
ruff format --check .
uvicorn app.main:app --reload
```

AI providers are configured with `GEMINI_API_KEY` / `GROQ_API_KEY` (server
only). Without keys, `/chat` returns a clean `503`; the smoke tests skip.

M4A adds the secure tool gateway: static typed registry, per-user
permissions, durable execution records, append-only audit, and three
read-only demonstration tools. Executors never run outside the gateway.

Design references: `docs/api.md`, `docs/tool-registry.md`,
`docs/agent-specifications.md`, `docs/backend-data-access.md`,
`docs/security-model.md`.
