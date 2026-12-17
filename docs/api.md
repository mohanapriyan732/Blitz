# BLITZ API Reference

Status: M2. Base path `/v1` (versioned), plus system endpoints.
Interactive OpenAPI: `/docs` and `/openapi.json` when the service runs.

Related: [Backend data access](./backend-data-access.md) ·
[Database design](./database-design.md) · [Security model](./security-model.md)

---

## 1. Authentication

All `/v1/*` endpoints require a Supabase access token:

```
Authorization: Bearer <supabase-jwt>
```

The API verifies signature (JWKS), issuer, audience and expiry, and derives the
user id from the `sub` claim. **A user id supplied in a body, path or header is
never trusted** - unknown body fields are rejected with `422`.

Missing/invalid/expired tokens always return `401` with
`WWW-Authenticate: Bearer`.

## 2. Error envelope

Every error uses one shape:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Conversation not found",
    "details": null
  }
}
```

| Code | Typical status |
|---|---|
| `UNAUTHORIZED` | 401 |
| `FORBIDDEN` | 403 |
| `NOT_FOUND` | 404 |
| `METHOD_NOT_ALLOWED` | 405 |
| `VALIDATION_ERROR` | 400, 422 |
| `CONFLICT` | 409 |
| `PAYLOAD_TOO_LARGE` | 413 |
| `RATE_LIMITED` | 429 |
| `DATABASE_UNAVAILABLE` | 503 |
| `INTERNAL_ERROR` | 500 |

Validation `details` contain only `loc`, `type` and `msg` - never the rejected
input value. Cross-user and nonexistent resources return the **same** `404`, so
existence is not leaked.

## 3. Pagination

List endpoints share query parameters:

| Parameter | Range | Default |
|---|---|---|
| `limit` | 1-100 | 50 |
| `offset` | 0-100000 | 0 |

Response:

```json
{ "items": [], "limit": 50, "offset": 0, "has_more": false }
```

Ordering is documented per endpoint and is deterministic (tie-broken by id).
Invalid values return `422`.

## 4. Limits and rate limiting

| Limit | Value |
|---|---|
| Request body | 1 MiB (configurable) |
| Message content | 8,000 characters |
| Memory content | 4,000 characters |
| Conversation title | 500 characters |
| Device name | 100 characters |
| Requests per user | 120/minute (in-memory, per instance) |

The rate limiter is real but single-instance; a distributed limiter is planned
before multi-instance deployment. Exceeding it returns `429` with
`Retry-After`.

## 5. Endpoints

### System (public)

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness. No database access. Always `200` when the process is up. |
| GET | `/health/database` | Database reachability, latency and pool stats. `200` up, `503` down. Never exposes the DSN. |

### Identity

| Method | Path | Description |
|---|---|---|
| GET | `/v1/me` | The caller's identity (`user_id`, `email`, `role` from the JWT) and profile (`display_name`, `timezone`, `locale`, `preferences`, `daily_ai_request_limit`, timestamps). |

### Devices

| Method | Path | Description |
|---|---|---|
| GET | `/v1/devices` | Active devices of the caller, paginated. FCM tokens are never returned. |
| POST | `/v1/devices` | Register a device. `201`; `409` if the FCM token is already registered. |
| DELETE | `/v1/devices/{device_id}` | Deactivate and revoke the push token. `204`; `404` if not owned/missing. |

`POST` body:

```json
{
  "device_name": "Pixel 9",
  "platform": "android",
  "app_version": "0.1.0",
  "android_sdk": 35,
  "fcm_token": "...",
  "timezone": "Europe/Berlin"
}
```

`platform` is one of `android`, `web`, `ios`; `android_sdk` 21-100.

### Conversations

| Method | Path | Description |
|---|---|---|
| POST | `/v1/conversations` | Create. `201`. Body: `{"title": "optional"}`. |
| GET | `/v1/conversations` | List own conversations (`include_archived=false` by default), paginated, most recently active first. |
| GET | `/v1/conversations/{conversation_id}` | Fetch one. `404` if not owned/missing. |
| DELETE | `/v1/conversations/{conversation_id}` | Delete and cascade messages. `204`. |

### Messages

| Method | Path | Description |
|---|---|---|
| POST | `/v1/conversations/{conversation_id}/messages` | Persist a **user** message. `201`; `200` on idempotent replay. |
| GET | `/v1/conversations/{conversation_id}/messages` | Own messages, newest first, paginated. |

`POST` body:

```json
{ "content": "hello", "client_message_id": "optional-retry-key" }
```

With `client_message_id`, retries are idempotent: the original message is
returned (status `200`) and no duplicate is created. The id is unique per
conversation. No assistant/LLM response is generated in M2.

### Memories

| Method | Path | Description |
|---|---|---|
| POST | `/v1/memories` | Create a memory. `201`. `source` is server-controlled (`manual`). |
| GET | `/v1/memories` | Active memories, newest first, paginated; optional `kind` filter. |
| DELETE | `/v1/memories/{memory_id}` | Soft delete (`deleted_at`), hidden immediately. `204`; `404` if not owned/already deleted. |

`POST` body:

```json
{ "kind": "preference", "content": "likes tea", "importance": 4 }
```

`kind` ∈ `preference`, `fact`, `episodic`, `instruction`; `importance` 1-5.

## 6. Status codes summary

`200` read/replay · `201` created · `204` deleted · `400` malformed request ·
`401` unauthenticated · `404` missing/not owned · `409` conflict ·
`413` body too large · `422` validation · `429` rate limited ·
`500` unexpected · `503` database unavailable.

## 7. Not in M2

LLM responses, streaming, message editing, conversation archive/rename,
profile updates, memory search by meaning (embeddings arrive with M3), device
command delivery, approvals and automations.
