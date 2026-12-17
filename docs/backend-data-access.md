# Backend Data Access and Repository Design

Status: M2.
Related: [Database design](./database-design.md) · [API reference](./api.md) ·
[Security model](./security-model.md)

---

## 1. Constraints

- The API connects to Supabase PostgreSQL with a **privileged role**
  (`service_role` semantics). RLS does not protect these queries, so ownership
  must be enforced in code.
- Free-tier hosts sleep and restart. The process must tolerate a database that
  is temporarily unreachable and recover without losing requests silently.
- Supabase may sit behind a PgBouncer transaction pooler, which does not
  support prepared-statement caching across transactions.
- Android is untrusted: only the verified JWT identifies the user.

## 2. Connection lifecycle

Implemented in `cloud/api/app/db.py` with `asyncpg`.

```
FastAPI lifespan
  └── Database.start()      attempts the pool once; failure is logged, not fatal
        └── _ensure_pool()  lazy create, asyncio.Lock, retry cooldown
  └── request
        └── Database.connection()   acquire; connection errors -> DatabaseUnavailable (503)
        └── Database.transaction()  acquire + BEGIN/COMMIT/ROLLBACK
  └── Database.close()      graceful pool shutdown at app shutdown
```

Properties:

- **No silent assumption of availability.** `DatabaseUnavailable` maps to
  `503 DATABASE_UNAVAILABLE` with `Retry-After`. `/health` stays `200`;
  `/health/database` reports `503` and latency/pool diagnostics.
- **Lazy recovery.** Pool creation is retried on demand after a cooldown
  (`DB_RETRY_SECONDS`), so a database that returns after an outage is picked
  up without a restart.
- **Bounded waits.** Acquire timeout and command timeout prevent a stuck query
  from holding a request forever.
- **Pooler-safe.** `DB_STATEMENT_CACHE_SIZE` defaults to `0` (no prepared
  statement cache across transactions). Direct connections may raise it.
- **Explicit JSON codecs.** `json`/`jsonb` are decoded to Python objects, not
  raw strings.
- **No credential exposure.** The DSN is only used by asyncpg; it is never
  logged or returned by diagnostics.

During `supabase start`-based development the DB is at
`postgresql://postgres:postgres@127.0.0.1:54322/postgres`.

## 3. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | - | Postgres DSN (server-only) |
| `DB_POOL_MIN_SIZE` | 1 | Pool floor |
| `DB_POOL_MAX_SIZE` | 5 | Pool ceiling (free tier: keep small) |
| `DB_COMMAND_TIMEOUT_SECONDS` | 10 | Per-query timeout |
| `DB_ACQUIRE_TIMEOUT_SECONDS` | 5 | Connection wait |
| `DB_STATEMENT_CACHE_SIZE` | 0 | 0 for transaction poolers |
| `DB_RETRY_SECONDS` | 5 | Cooldown between connection attempts |

## 4. Ownership model

Every repository function takes `user_id` as a required argument. The caller
(routers) always passes the UUID from the verified JWT.

Rules, checked in review and tests:

1. Every `SELECT`/`UPDATE`/`DELETE` includes `user_id = $n` (or `id = $n` for
   `profiles`, where the row id *is* the user id).
2. Every `INSERT` sets `user_id` explicitly.
3. A requested id belonging to another user produces `None`/`False` and the
   router returns the same `404` as for a missing row - never `403`, which
   would confirm existence.
4. No repository accepts a user id from the request payload. Pydantic models
   forbid unknown fields, so `user_id` in a body is a `422`.
5. Database composite foreign keys (`messages → conversations`,
   `memories → messages`) are a second line of defense against cross-user
   references.
6. Raw `asyncpg.Record` objects never leave the repository; rows are mapped to
   contracts explicitly.

The test suite runs the API with a superuser connection, so cross-user tests
prove repository scoping rather than RLS. The separate RLS suite proves the
client-facing policies.

## 5. Repository modules

| Module | Operations |
|---|---|
| `profiles` | `get_by_user_id` |
| `devices` | `list_page`, `create`, `deactivate` |
| `conversations` | `create`, `list_page`, `get`, `exists`, `delete`, `touch_last_message` |
| `messages` | `create_user_message` (idempotent), `list_page` |
| `memories` | `create`, `list_page` (kind filter), `soft_delete` |

All SQL is static text with `$n` parameters (no string interpolation of
values). `_COLUMNS` constants are the only interpolated fragments.

## 6. Transactions

| Operation | Boundary |
|---|---|
| Create conversation / memory / device | Single statement; no explicit transaction |
| Post message | Transaction: ownership check + insert + `last_message_at` update |
| Delete conversation | Single statement; `ON DELETE CASCADE` removes messages |
| Deactivate device | Single statement |
| Soft-delete memory | Single statement |

Posting a message is the only multi-write path in M2. If the conversation is
deleted concurrently between the ownership check and the insert, the foreign
key fails and the API returns `404` after rolling back.

## 7. Idempotency

`POST .../messages` with `client_message_id`:

- unique partial index `(conversation_id, client_message_id)`;
- `INSERT ... ON CONFLICT DO NOTHING RETURNING ...`;
- on conflict, select and return the existing row with `200`;
- the same client id in a different conversation is a different message.

## 8. Error mapping

| Source | Response |
|---|---|
| `DatabaseUnavailable` | `503 DATABASE_UNAVAILABLE` (+ `Retry-After: 5`) |
| `asyncpg.UniqueViolationError` | `409 CONFLICT` (constraint values not leaked) |
| `asyncpg.ForeignKeyViolationError` in message posting | `404 NOT_FOUND` |
| `ApiError` (raised by routers) | Its status/code |
| `RequestValidationError` | `422 VALIDATION_ERROR` |
| Unhandled `PostgresError` | `500 INTERNAL_ERROR`; logs type + SQLSTATE only |
| Other unhandled exception | `500 INTERNAL_ERROR`; logged with request id |

## 9. Logging and redaction

Request logs contain request id, method, path, status and duration. The query
string, bodies, authorization headers, tokens and message/memory contents are
never logged. Database errors are logged without row values (Postgres error
messages can embed them).

## 10. Testing strategy

| Suite | Runner | What it proves |
|---|---|---|
| `tests/test_repositories.py` | pgserver PostgreSQL 16 | Scoping, idempotency, soft delete, pagination |
| `tests/test_api_*.py` | pgserver + ASGI client | Endpoints, two-user isolation, limits, logging |
| `tests/test_db.py` | pgserver + dead DSN | Pool lifecycle, 503 behavior, transaction rollback |
| `supabase/tests/rls_isolation.sql` | Supabase (CI) or PostgreSQL with auth emulation | Client RLS policies, anon denial, service-role bypass |

`pgserver` starts a real PostgreSQL for local/CI runs, so no mocks stand in for
the database. This is PostgreSQL-compatible verification: Supabase-specific
behavior (Auth, PostgREST, pooler) still requires the Supabase stack and is
covered by the Database CI workflow.

Set `TEST_DATABASE_URL` to use an existing disposable PostgreSQL server
instead of pgserver. The test database is created and dropped automatically.

## 11. Known limitations (M2)

- Offset pagination can shift under concurrent inserts; cursor pagination is a
  later improvement.
- The rate limiter is per process, not distributed.
- The pool is not invalidated when all connections die; a restart may be
  required after a long database outage.
- No read/write splitting, connection retries per query, or circuit breaker
  yet.
- Memories have no embedding search until M3; `deleted_at` purge is an M4
  scheduler job.
- The Supabase pooler path is configured but not exercised end-to-end in M2.
