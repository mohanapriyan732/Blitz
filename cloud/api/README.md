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
├── contracts/         Typed request/response models
├── repositories/      SQL scoped by the verified user id
└── routers/           system, identity, devices, conversations, messages,
                       chat, memories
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

Design references: `docs/api.md`, `docs/agent-specifications.md`,
`docs/backend-data-access.md`, `docs/security-model.md`.
