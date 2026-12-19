# Local Development and Deployment

Status: M2. Everything below was exercised in the M2 environment except the
Docker-dependent Supabase stack (no Docker on the development machine - see
"Database" below and the completion report).

---

## 1. Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Git | 2.40+ | everything |
| Python | 3.12+ | FastAPI service, tests |
| Node.js + npm/npx | 20+ | Supabase CLI via npx, Edge Functions (later) |
| Docker Desktop (or Podman) | current | local Supabase stack (optional for API tests) |
| PostgreSQL client (`psql`) | 15+ | running the RLS suite |
| JDK | 17+ | Android only (M5) |
| Android Studio | current | Android only (M5) |

The Supabase CLI is run through `npx supabase@latest`; no global install is
required.

## 2. First checkout

```powershell
git clone https://github.com/mohanapriyan732/Blitz.git
cd Blitz
Copy-Item .env.example .env
```

Fill `.env` with real values. Never commit it. The template marks each variable
as PUBLIC (safe in Android) or SERVER-ONLY.

## 3. API service (cloud/api)

```powershell
cd cloud/api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
ruff check .
ruff format --check .
```

On macOS/Linux use `source .venv/bin/activate`.

### Firebase / FCM (optional)

Push delivery needs a Firebase project; everything else works without it.

- Android: place the public `google-services.json` in `android/app/`
  (gitignored). Without it the app builds and push registration is inert.
- Server: set the server-only `FCM_PROJECT_ID` and
  `FCM_SERVICE_ACCOUNT_JSON` (inline JSON or a path to the service-account
  file). Never commit or log it.
- Without credentials, delivery rows stay queued and notifications remain
  available through the in-app API. The push tick is a no-op.
- Delivery retries are bounded (`PUSH_MAX_ATTEMPTS`) with exponential backoff;
  permanent FCM errors clear the invalid device token.

### Google Calendar / Gmail (optional)

1. In Google Cloud Console create an OAuth client of type "Web application"
   and enable the Calendar API and Gmail API.
2. Authorized redirect URI: your API's
   `/v1/integrations/google/callback` (e.g.
   `http://localhost:8000/v1/integrations/google/callback`).
3. Set `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`,
   `GOOGLE_OAUTH_REDIRECT_URI` and a 32-byte `INTEGRATION_TOKEN_KEY`.
4. Without these, the app runs normally and the Integrations screen reports
   that Google integration is not configured.

Run locally:

```powershell
uvicorn app.main:app --reload --port 8000
```

To load the repository-root `.env` (the app reads the process environment, not
`.env` directly), run from `cloud/api`:

```powershell
uvicorn app.main:app --reload --port 8000 --env-file ../../.env
```

- `GET /health` is public and needs no configuration.
- `GET /health/database` reports database reachability.
- `/v1/*` requires `SUPABASE_URL` and a valid Supabase access token.

### Tests and the database

`pytest` starts a real PostgreSQL server through the `pgserver` dev dependency
(bundled binaries, no Docker). It creates a throwaway database, applies
`supabase/migrations`, and runs repository/API integration tests against it.
To use an existing disposable server instead:

```powershell
$env:TEST_DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/postgres"
pytest
```

The test database is created and dropped automatically. These are
PostgreSQL-compatible tests, not a Supabase stack run.

If PowerShell blocks activation: `Set-ExecutionPolicy -Scope Process Bypass`.

## 4. Database (Supabase)

Docker is required for the local Supabase stack.

```powershell
npx supabase start
npx supabase db reset --no-seed
```

Local database: `127.0.0.1:54322`, user `postgres`, password `postgres`
(local only).

Run the RLS isolation suite:

```powershell
psql "postgresql://postgres:postgres@127.0.0.1:54322/postgres" `
  -v ON_ERROR_STOP=1 -f supabase/tests/rls_isolation.sql
```

Without `psql`, use the container:

```powershell
Get-Content supabase/tests/rls_isolation.sql -Raw |
  docker exec -i supabase_db_Blitz psql -U postgres -d postgres -v ON_ERROR_STOP=1
```

Stop with `npx supabase stop` (`--no-backup` discards data).

### Adding a migration

```powershell
npx supabase migration new add_something
# edit supabase/migrations/<timestamp>_add_something.sql
npx supabase db reset --no-seed
```

Forward-only; RLS policies and tests ship in the same change;
`supabase db reset` must reproduce the schema from migrations alone.

## 5. Environment variables

Full template: `.env.example`. Essentials:

| Variable | Purpose |
|---|---|
| `SUPABASE_URL` | project URL (JWT issuer is derived from it) |
| `SUPABASE_JWKS_URL` | JWKS endpoint for signature verification |
| `SUPABASE_JWT_AUDIENCE` | expected `aud` (default `authenticated`) |
| `SUPABASE_JWT_ISSUER` | expected `iss` (default `<SUPABASE_URL>/auth/v1`) |
| `SUPABASE_SERVICE_ROLE_KEY` | server only - bypasses RLS |
| `DATABASE_URL` | Postgres DSN (server only; pooled connection recommended) |
| `DB_POOL_MAX_SIZE` | connection pool ceiling (keep small on free tier) |
| `DB_STATEMENT_CACHE_SIZE` | `0` when using the Supabase transaction pooler |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | server only - agent providers (M3+) |
| `APPROVAL_TOKEN_SECRET` | server only - approval grants (M4) |
| `INTERNAL_DISPATCH_SECRET` | server only - Edge Function to API HMAC (M4) |

Android will receive only `SUPABASE_URL` and the anon key.

### AI providers (M3)

- Set `GEMINI_API_KEY` and/or `GROQ_API_KEY` in `.env` (server only). A
  provider without a key is skipped; with none configured, chat returns
  `503 PROVIDER_UNAVAILABLE`.
- `LLM_PROVIDER_ORDER` controls fallback order (default `gemini,groq`);
  `GEMINI_MODEL` / `GROQ_MODEL` select models.
- Timeouts, retries, cooldown, context size, memory limit and the daily quota
  use the `LLM_*`, `CONTEXT_*` and `MEMORY_*` variables in `.env.example`.
- Live smoke tests are skipped without keys and never print secrets:

  ```powershell
  pytest -m smoke
  ```

- Keys never ship in the Android app and are never committed.

## 6. Continuous integration

| Workflow | Trigger paths | Steps |
|---|---|---|
| `API CI` | `cloud/api/**`, `supabase/migrations/**`, `shared/contracts/**` | install, `ruff check`, `ruff format --check`, `pytest` (real PostgreSQL via pgserver) |
| `Database CI` | `supabase/**`, `shared/contracts/**` | `supabase start`, `db reset --no-seed`, RLS isolation suite with psql |

Database CI needs Docker, which GitHub-hosted runners provide. API CI needs no
Docker.

## 7. Deployment outline

For M4C, set `INTERNAL_DISPATCH_SECRET` in both the FastAPI environment and
the Supabase Edge Function secrets. See `supabase/cron.sql` for the Cron/pg_net
setup and `docs/execution-engine.md` for the signed dispatch protocol.

### Supabase

1. Create a project (free tier); note URL, anon key, service-role key and the
   pooled database connection string.
2. `npx supabase link --project-ref <ref>` and review pending migrations.
3. `npx supabase db push` after review - migrations are production code.
4. Configure Auth (email OTP first) and Edge Function secrets.

### FastAPI

Deploy the stateless service to a free-tier host (Render/Fly, decision D1):

```powershell
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Set all server-only variables in the host's secret manager. Cold starts are
tolerated by design; the scheduler (M4) lives in the database.

### Android (M5+)

Built with JDK 17+, distributed via internal testing or a sideloaded APK.
Only the Supabase URL and anon key are embedded.

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `supabase start` fails: no Docker | Install/start Docker Desktop or Podman; native stacks are not supported on Windows |
| `401` from `/v1/*` | Expired token, wrong project URL/issuer, or wrong audience |
| `503 DATABASE_UNAVAILABLE` | `DATABASE_URL` missing/wrong or database unreachable; check `/health/database` |
| `SUPABASE_URL is required` | `.env` not loaded into the API process |
| PostgreSQL test startup is slow the first time | pgserver initializes a data directory once under `%TEMP%\blitz-pgserver` |
| `psql` not found | Install the PostgreSQL client or use the container command above |
| Android build fails with Java 8 | Install JDK 17+ and point Gradle at it |
