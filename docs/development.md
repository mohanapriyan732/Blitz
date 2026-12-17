# Local Development and Deployment

Status: M1. Everything below was exercised in the M1 environment except the
Docker-dependent local Supabase stack (no Docker on the M1 machine - see
"Database" below and the completion report).

---

## 1. Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Git | 2.40+ | everything |
| Python | 3.12+ | FastAPI service, tests |
| Node.js + npm/npx | 20+ | Supabase CLI via npx, Edge Functions (later) |
| Docker Desktop (or Podman) | current | local Supabase stack |
| PostgreSQL client (`psql`) | 15+ | running the RLS suite |
| JDK | 17+ | Android only (M5) |
| Android Studio | current | Android only (M5) |

The Supabase CLI is run through `npx supabase@latest`; no global install is
required. Pin a version in CI when reproducibility matters.

## 2. First checkout

```powershell
git clone <repo-url> Blitz
cd Blitz
Copy-Item .env.example .env
```

Fill `.env` with real values. Never commit it. The template marks each
variable as PUBLIC (safe in Android) or SERVER-ONLY.

## 3. API service (cloud/api)

```powershell
cd cloud/api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
ruff check .
```

On macOS/Linux use `source .venv/bin/activate`.

Run locally:

```powershell
uvicorn app.main:app --reload --port 8000
```

- `GET /health` is public and needs no configuration.
- `GET /v1/me` requires `SUPABASE_URL`, `SUPABASE_JWT_AUDIENCE` and a valid
  Supabase access token in `Authorization: Bearer <jwt>`.

If PowerShell blocks activation: `Set-ExecutionPolicy -Scope Process Bypass`.

## 4. Database (Supabase)

Docker is required for the local stack.

```powershell
npx supabase start
npx supabase db reset --no-seed
```

`db reset` applies every migration in `supabase/migrations` in order. The
local database listens on `127.0.0.1:54322` (user `postgres`, password
`postgres` by default - local only).

Run the RLS isolation suite:

```powershell
psql "postgresql://postgres:postgres@127.0.0.1:54322/postgres" `
  -v ON_ERROR_STOP=1 -f supabase/tests/rls_isolation.sql
```

If `psql` is not installed, use the PostgreSQL client from the running
container instead:

```powershell
Get-Content supabase/tests/rls_isolation.sql -Raw |
  docker exec -i supabase_db_Blitz psql -U postgres -d postgres -v ON_ERROR_STOP=1
```

(Create the container name shown by `npx supabase status`; `supabase_db_Blitz`
follows from `project_id` in `supabase/config.jsonc`.)

Stop the stack with `npx supabase stop` (add `--no-backup` to discard data).

### Adding a migration

```powershell
npx supabase migration new add_something
# edit supabase/migrations/<timestamp>_add_something.sql
npx supabase db reset --no-seed
```

Rules: forward-only, RLS policies and tests in the same change, and
`supabase db reset` must reproduce the schema from migrations alone.

## 5. Environment variables

The full template is `.env.example`. Server-side essentials:

| Variable | Purpose |
|---|---|
| `SUPABASE_URL` | project URL (also used to derive the JWT issuer) |
| `SUPABASE_JWKS_URL` | JWKS endpoint for JWT signature verification |
| `SUPABASE_JWT_AUDIENCE` | expected `aud` (default `authenticated`) |
| `SUPABASE_JWT_ISSUER` | expected `iss` (default `<SUPABASE_URL>/auth/v1`) |
| `SUPABASE_SERVICE_ROLE_KEY` | server only - bypasses RLS |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | server only - agent providers (M2+) |
| `APPROVAL_TOKEN_SECRET` | server only - approval grant hashing (M4) |
| `INTERNAL_DISPATCH_SECRET` | server only - Edge Function to API HMAC (M4) |

Android will receive only `SUPABASE_URL` and the anon key.

## 6. Continuous integration

Two GitHub Actions workflows, path-filtered:

| Workflow | Trigger paths | Steps |
|---|---|---|
| `API CI` | `cloud/api/**`, `shared/contracts/**` | pip install, `ruff check`, `pytest` (includes contract drift tests) |
| `Database CI` | `supabase/**`, `shared/contracts/**` | `supabase start`, `db reset --no-seed`, RLS isolation suite with psql |

The database job needs Docker, which GitHub-hosted runners provide. Both jobs
are the source of truth for "green" - a local run on a machine without Docker
covers only part of the stack.

## 7. Deployment outline

### Supabase

1. Create a project (free tier) and note the URL, anon key and service-role
   key.
2. `npx supabase link --project-ref <ref>` and review pending migrations
   (`npx supabase db diff`).
3. `npx supabase db push` only after review - migrations are production code.
4. Configure Auth (email OTP first) and set Edge Function secrets
   (`SUPABASE_SERVICE_ROLE_KEY`, `INTERNAL_DISPATCH_SECRET`, provider keys as
   needed).

### FastAPI

Deploy the stateless service to a free-tier host (Render/Fly, decision D1 in
the roadmap):

```powershell
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Set all server-only environment variables in the host's secret manager. Cold
starts are expected and tolerated by design; the scheduler lives in the
database.

### Android (M5+)

Built with JDK 17+ and distributed via internal testing or a sideloaded APK
during development. It embeds only the Supabase URL and anon key.

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `supabase start` fails: no Docker | Install/start Docker Desktop or Podman; native stacks are not supported on Windows |
| `401` from `/v1/me` | Expired token, wrong project URL/issuer, or wrong audience |
| `SUPABASE_URL is required` | `.env` not loaded into the API process |
| `psql` not found | Install the PostgreSQL client or use the container command above |
| Android build fails with Java 8 | Install JDK 17+ and set it for Gradle |
