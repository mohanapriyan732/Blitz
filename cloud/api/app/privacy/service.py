"""Privacy lifecycle: user data export and account deletion.

The export selects explicit safe columns only - never tokens, credentials,
FCM registration tokens or internal replay records. Every query is scoped by
the authenticated user id.
"""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.config import Settings
from app.db import Database
from app.errors import ApiError, ErrorCode
from app.privacy.account import AccountDeletionError, AccountDeletionGateway

logger = logging.getLogger("blitz.privacy")

_EXPORT_SCHEMA_VERSION = 1

# Explicit columns only. $1 = user id, $2 = row limit.
_SECTIONS: tuple[tuple[str, str], ...] = (
    (
        "devices",
        "select id, device_name, platform, app_version, android_sdk, timezone, "
        "is_active, last_seen_at, created_at from public.devices "
        "where user_id = $1 order by created_at limit $2",
    ),
    (
        "conversations",
        "select id, title, last_message_at, archived_at, created_at "
        "from public.conversations where user_id = $1 order by created_at limit $2",
    ),
    (
        "messages",
        "select id, conversation_id, role, content, created_at, provider, model "
        "from public.messages where user_id = $1 order by created_at limit $2",
    ),
    (
        "memories",
        "select id, kind, content, importance, confidence, source, origin, "
        "archived_at, expires_at, review_at, deleted_at, created_at, updated_at "
        "from public.memories where user_id = $1 order by created_at limit $2",
    ),
    (
        "projects",
        "select id, title, goal, constraints, status, completion_criteria, "
        "verification_note, verified_at, created_at, updated_at, finished_at "
        "from public.projects where user_id = $1 order by created_at limit $2",
    ),
    (
        "project_milestones",
        "select id, project_id, title, sequence, status, completion_criteria, "
        "completed_at, created_at from public.project_milestones "
        "where user_id = $1 order by created_at limit $2",
    ),
    (
        "project_tasks",
        "select id, project_id, milestone_id, title, description, kind, status, "
        "depends_on, requires_approval, approved_at, attempt_count, last_error, "
        "completion_note, completed_at, created_at from public.project_tasks "
        "where user_id = $1 order by created_at limit $2",
    ),
    (
        "project_events",
        "select id, project_id, kind, actor, task_id, detail, created_at "
        "from public.project_events where user_id = $1 order by created_at limit $2",
    ),
    (
        "workflows",
        "select id, title, description, status, plan, created_at, updated_at "
        "from public.workflows where user_id = $1 order by created_at limit $2",
    ),
    (
        "workflow_steps",
        "select id, workflow_id, sequence_number, tool_id, tool_version, arguments, "
        "status, requires_approval, attempt_count, max_attempts, last_error_category, "
        "created_at from public.workflow_steps where user_id = $1 "
        "order by created_at limit $2",
    ),
    (
        "workflow_executions",
        "select id, workflow_id, status, current_step_sequence, retry_count, failure, "
        "started_at, finished_at, created_at from public.workflow_executions "
        "where user_id = $1 order by created_at limit $2",
    ),
    (
        "approval_requests",
        "select id, workflow_id, workflow_execution_id, tool_id, action_summary, "
        "status, expires_at, decided_at, created_at from public.approval_requests "
        "where user_id = $1 order by created_at limit $2",
    ),
    (
        "notifications",
        "select id, type, title, body, workflow_id, workflow_execution_id, "
        "automation_id, approval_id, read_at, created_at from public.notifications "
        "where user_id = $1 order by created_at limit $2",
    ),
    (
        "plan_drafts",
        "select id, request, status, plan, questions, answers, workflow_id, created_at "
        "from public.plan_drafts where user_id = $1 order by created_at limit $2",
    ),
    (
        "proactive_suggestions",
        "select id, category, title, body, reason, status, created_at "
        "from public.proactive_suggestions where user_id = $1 "
        "order by created_at limit $2",
    ),
    (
        "agent_runs",
        "select id, request, status, result, error, calls_used, output_tokens_used, "
        "created_at, updated_at from public.agent_runs where user_id = $1 "
        "order by created_at limit $2",
    ),
    (
        "agent_steps",
        "select id, run_id, sequence, role, status, output, output_tokens, "
        "latency_ms, created_at from public.agent_steps where user_id = $1 "
        "order by created_at limit $2",
    ),
    (
        "integrations",
        "select id, provider, external_email, scopes, status, created_at, updated_at "
        "from public.integrations where user_id = $1 order by created_at limit $2",
    ),
    (
        "tool_permissions",
        "select tool_id, decision, expires_at, revoked_at, updated_at "
        "from public.tool_permissions where user_id = $1 order by tool_id limit $2",
    ),
)

_SINGLETON_SECTIONS: tuple[tuple[str, str], ...] = (
    (
        "memory_preferences",
        "select auto_extraction, updated_at from public.memory_preferences where user_id = $1",
    ),
    (
        "notification_preferences",
        "select push_enabled, workflow_completed, workflow_failed, approval_required, "
        "automation, system_alert, proactive, updated_at "
        "from public.notification_preferences where user_id = $1",
    ),
    (
        "proactive_preferences",
        "select enabled, calendar_suggestions, approval_suggestions, "
        "workflow_suggestions, goal_suggestions, quiet_hours_start, quiet_hours_end, "
        "max_per_day, updated_at from public.proactive_preferences where user_id = $1",
    ),
)


def _jsonable(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, bytes):  # defensive: never export binary secrets
        return "[redacted]"
    return value


class PrivacyService:
    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        account_deleter: AccountDeletionGateway | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._deleter = account_deleter

    async def export(self, user_id: UUID) -> dict[str, Any]:
        limit = max(1, self._settings.privacy_export_max_rows)
        async with self._db.connection() as conn:
            profile = await conn.fetchrow(
                "select display_name, timezone, locale, preferences, "
                "daily_ai_request_limit, created_at, updated_at "
                "from public.profiles where id = $1",
                user_id,
            )
            sections: dict[str, Any] = {}
            for name, sql in _SECTIONS:
                rows = await conn.fetch(sql, user_id, limit + 1)
                sections[name] = {
                    "items": [_jsonable(dict(row)) for row in rows[:limit]],
                    "truncated": len(rows) > limit,
                }
            for name, sql in _SINGLETON_SECTIONS:
                row = await conn.fetchrow(sql, user_id)
                sections[name] = {
                    "items": [_jsonable(dict(row))] if row else [],
                    "truncated": False,
                }
        return {
            "schema_version": _EXPORT_SCHEMA_VERSION,
            "generated_at": datetime.now(UTC).isoformat(),
            "user_id": str(user_id),
            "profile": _jsonable(dict(profile)) if profile else None,
            "sections": sections,
        }

    async def delete_account(self, user_id: UUID) -> None:
        if self._deleter is None:
            raise ApiError(
                503,
                ErrorCode.SERVICE_UNAVAILABLE,
                "Account deletion is not configured on this server.",
            )
        # Remove stored provider credentials first. Revoking them at Google is
        # best effort and only possible when the OAuth client is configured;
        # the auth-user deletion cascades every remaining row.
        async with self._db.transaction() as conn:
            credentials = await conn.fetch(
                "select access_token_enc, refresh_token_enc "
                "from public.integration_credentials where user_id = $1",
                user_id,
            )
            await conn.execute(
                "delete from public.integration_credentials where user_id = $1", user_id
            )
            await conn.execute(
                "update public.integrations set status = 'revoked' where user_id = $1",
                user_id,
            )
        await self._revoke(credentials)

        try:
            await self._deleter.delete_user(user_id)
        except AccountDeletionError as exc:
            raise ApiError(502, ErrorCode.PROVIDER_UNAVAILABLE, str(exc)) from exc

    async def _revoke(self, credentials) -> None:
        if not credentials:
            return
        if not (
            self._settings.integration_token_key
            and self._settings.google_oauth_client_id
            and self._settings.google_oauth_client_secret
        ):
            return
        provider = None
        try:
            from app.integrations.crypto import TokenCipher
            from app.integrations.oauth import GoogleOAuthProvider

            cipher = TokenCipher(self._settings.integration_token_key)
            provider = GoogleOAuthProvider(self._settings)
            for row in credentials:
                encrypted = row["refresh_token_enc"] or row["access_token_enc"]
                try:
                    await provider.revoke(cipher.decrypt(encrypted))
                except Exception:
                    logger.warning("provider token revocation failed")
        except Exception:
            logger.warning("provider token revocation was not possible")
        finally:
            if provider is not None:
                await provider.aclose()

    async def aclose(self) -> None:
        close = getattr(self._deleter, "aclose", None)
        if close is not None:
            await close()
