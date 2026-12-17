# Cloud API

FastAPI service - the trusted server boundary of BLITZ. Holds server-only
secrets (Supabase service role, AI provider keys) and never exposes them to
the Android client.

M2 delivers the data foundation:

```
app/
├── main.py            create_app() factory, lifespan, router wiring
├── config.py          Environment settings (JWT, database pool, limits)
├── auth.py            Supabase JWT verification (JWKS, iss, aud, exp, sub)
├── db.py              asyncpg pool lifecycle, transactions, 503 degradation
├── deps.py            Shared FastAPI dependencies
├── errors.py          Typed errors + one error envelope
├── middleware.py      Request id/logging, body-size limit
├── rate_limit.py      RateLimiter protocol + in-memory fixed window
├── contracts/         Typed request/response models
├── repositories/      SQL scoped by the verified user id (profiles, devices,
│                      conversations, messages, memories)
└── routers/           system, identity, devices, conversations, messages, memories
```

Run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest          # starts a real PostgreSQL via pgserver
ruff check .
uvicorn app.main:app --reload
```

Configuration: copy `../../.env.example` to `../../.env`. `DATABASE_URL`,
`SUPABASE_SERVICE_ROLE_KEY` and provider keys are server-only.

Design references: `docs/api.md`, `docs/backend-data-access.md`,
`docs/security-model.md`.
