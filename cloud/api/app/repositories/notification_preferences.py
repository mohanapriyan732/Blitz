"""Notification preferences (user-scoped; writes are service-only)."""

from uuid import UUID

import asyncpg

from app.contracts import NotificationPreferencesResponse, NotificationPreferencesUpdate

_COLUMNS = (
    "push_enabled, workflow_completed, workflow_failed, approval_required, "
    "automation, system_alert, proactive, updated_at"
)

# Fixed whitelist: notification type -> preference column.
_CATEGORY_COLUMN = {
    "workflow_completed": "workflow_completed",
    "workflow_failed": "workflow_failed",
    "approval_required": "approval_required",
    "automation_executed": "automation",
    "automation_skipped": "automation",
    "automation_failed": "automation",
    "system_alert": "system_alert",
    "proactive_suggestion": "proactive",
}


def _response(row: asyncpg.Record) -> NotificationPreferencesResponse:
    return NotificationPreferencesResponse(
        push_enabled=row["push_enabled"],
        workflow_completed=row["workflow_completed"],
        workflow_failed=row["workflow_failed"],
        approval_required=row["approval_required"],
        automation=row["automation"],
        system_alert=row["system_alert"],
        proactive=row["proactive"],
        updated_at=row["updated_at"],
    )


async def get(conn: asyncpg.Connection, user_id: UUID) -> NotificationPreferencesResponse:
    row = await conn.fetchrow(
        f"""
        insert into public.notification_preferences (user_id)
        values ($1)
        on conflict (user_id) do nothing
        returning {_COLUMNS}
        """,
        user_id,
    )
    if row is None:
        row = await conn.fetchrow(
            f"select {_COLUMNS} from public.notification_preferences where user_id = $1",
            user_id,
        )
    return _response(row)


async def update(
    conn: asyncpg.Connection, user_id: UUID, payload: NotificationPreferencesUpdate
) -> NotificationPreferencesResponse:
    changes = payload.model_dump(exclude_unset=True)
    changes = {key: value for key, value in changes.items() if value is not None}
    row = await conn.fetchrow(
        f"""
        insert into public.notification_preferences
            (user_id, push_enabled, workflow_completed, workflow_failed,
             approval_required, automation, system_alert, proactive)
        values ($1, coalesce($2, true), coalesce($3, true), coalesce($4, true),
                coalesce($5, true), coalesce($6, true), coalesce($7, true),
                coalesce($8, true))
        on conflict (user_id) do update set
            push_enabled = coalesce($2, notification_preferences.push_enabled),
            workflow_completed = coalesce($3, notification_preferences.workflow_completed),
            workflow_failed = coalesce($4, notification_preferences.workflow_failed),
            approval_required = coalesce($5, notification_preferences.approval_required),
            automation = coalesce($6, notification_preferences.automation),
            system_alert = coalesce($7, notification_preferences.system_alert),
            proactive = coalesce($8, notification_preferences.proactive)
        returning {_COLUMNS}
        """,
        user_id,
        changes.get("push_enabled"),
        changes.get("workflow_completed"),
        changes.get("workflow_failed"),
        changes.get("approval_required"),
        changes.get("automation"),
        changes.get("system_alert"),
        changes.get("proactive"),
    )
    return _response(row)


async def enabled_for(conn: asyncpg.Connection, user_id: UUID, notification_type: str) -> bool:
    """Whether the user allows push for this category (default: allowed)."""
    column = _CATEGORY_COLUMN.get(notification_type, "system_alert")
    row = await conn.fetchrow(
        f"""
        select push_enabled, {column} as category
          from public.notification_preferences
         where user_id = $1
        """,
        user_id,
    )
    if row is None:
        return True
    return bool(row["push_enabled"] and row["category"])
