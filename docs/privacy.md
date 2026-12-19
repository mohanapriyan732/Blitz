# Privacy and data lifecycle

BLITZ stores user data in Supabase PostgreSQL and keeps only what the product
needs. This document describes what exists, how to export it, how deletion
works, and what is intentionally retained.

## Data inventory

| Data | Table(s) | Notes |
|---|---|---|
| Account identity | `auth.users`, `profiles` | Email/identity managed by Supabase Auth |
| Devices | `devices` | FCM registration tokens are stored here, never returned by APIs |
| Conversations and messages | `conversations`, `messages` | Chat content |
| Memories | `memories`, `memory_preferences` | User-controlled; soft delete then retention purge |
| Projects | `projects`, `project_milestones`, `project_tasks`, `project_events` | Includes notes and history |
| Workflows | `workflows`, `workflow_steps`, `workflow_executions`, `approval_requests`, `scheduled_occurrences` | Durable execution state |
| Planning | `plan_drafts` | Persisted previews |
| Proactive | `proactive_suggestions`, `proactive_preferences` | Reasons are stored for auditability |
| Agents | `agent_runs`, `agent_steps` | Bounded multi-agent state |
| Notifications | `notifications`, `notification_events`, `notification_deliveries`, `notification_preferences` | Deliveries contain no message content |
| Integrations | `integrations`, `integration_credentials`, `integration_oauth_states` | Tokens encrypted at rest, service-only |
| Tool audit | `tool_audit_logs`, `tool_execution_records`, `provider_usage`, `device_commands` | Append-only operational records |
| Replay protection | `dispatch_replays` | Nonces, short TTL |

Secrets are never stored in memory records, notifications, push payloads or
logs. Passwords, API keys and OAuth tokens are excluded from memory extraction;
integration tokens are encrypted with a server-only key.

## Export

`GET /v1/privacy/export` returns a JSON document for the authenticated user:
profile, devices (without push tokens), conversations, messages, memories,
projects and history, workflows and executions, approvals, notifications, plan
drafts, proactive suggestions, agent runs/steps, integration metadata (never
credentials), and tool grants. Each section is bounded by
`PRIVACY_EXPORT_MAX_ROWS` and reports `truncated: true` when more rows exist.
Provider usage and append-only audit logs are not included in the export; they
contain metadata only and are covered by the retention notes below.

## Account deletion

`DELETE /v1/privacy/account` with `{"confirm": "DELETE"}`:

1. Deletes stored integration credentials and marks integrations revoked.
   Revocation at Google is attempted only when the OAuth client is configured.
2. Deletes the Supabase Auth user through the Auth admin API
   (`SUPABASE_SERVICE_ROLE_KEY`, server-only). All app tables reference
   `auth.users` with `on delete cascade`, so user data is removed.

If the admin API is not configured the request returns `503` and nothing is
deleted. A provider failure returns `502`; credentials may already be removed,
so the operation is safe to retry. Issued JWTs remain valid until expiry but
find no rows.

## Retention

- Soft-deleted memories are hidden from retrieval immediately and purged after
  the retention window.
- Notifications are purged after `NOTIFICATION_RETENTION_DAYS` (read only),
  device commands after `DEVICE_COMMAND_RETENTION_DAYS` (terminal), occurrence
  records after `OCCURRENCE_RETENTION_DAYS` (skipped only).
- Push delivery rows cascade with their notification or device.
- Append-only audit records are retained for the documented audit window; they
  contain identifiers, hashes and status, never message content or secrets.
- Dispatch replay nonces expire after `DISPATCH_REPLAY_TTL_SECONDS`.

## User controls

Memory centre (view/edit/archive/delete/clear, disable extraction), integration
disconnect (revokes tokens), notification preferences, proactive preferences,
project cancellation, and account deletion.

## Documentation honesty

Real Supabase Auth admin deletion and Google revocation were not executed in
the development environment (no hosted Supabase or Google credentials); they
are covered by deterministic fakes and documented as pending real verification.
