"""Durable in-app notification service with event de-duplication."""

import logging
from uuid import UUID

from app.db import Database
from app.errors import not_found
from app.repositories import notifications

logger = logging.getLogger("blitz.notifications")

EVENT_TYPES = {
    "approval_required",
    "workflow_completed",
    "workflow_failed",
    "automation_executed",
    "automation_skipped",
    "automation_failed",
    "system_alert",
    "proactive_suggestion",
}


class NotificationService:
    def __init__(self, db: Database, push=None) -> None:
        self._db = db
        self._push = push

    async def emit(
        self,
        user_id: UUID,
        type: str,
        title: str,
        body: str,
        *,
        event_key: str | None = None,
        workflow_id: UUID | None = None,
        workflow_execution_id: UUID | None = None,
        automation_id: UUID | None = None,
        approval_id: UUID | None = None,
    ) -> UUID | None:
        """Create one notification; event_key makes repeated events idempotent."""
        if type not in EVENT_TYPES:
            raise ValueError("unknown notification type")
        if event_key and len(event_key) > 200:
            raise ValueError("event key too long")
        async with self._db.transaction() as conn:
            notification = await notifications.create(
                conn,
                user_id=user_id,
                type=type,
                title=title,
                body=body,
                workflow_id=workflow_id,
                workflow_execution_id=workflow_execution_id,
                automation_id=automation_id,
                approval_id=approval_id,
            )
            if event_key and not await notifications.dedupe_event(
                conn, event_key=event_key, user_id=user_id, notification_id=notification.id
            ):
                await conn.execute(
                    "delete from public.notifications where id = $1", notification.id
                )
                return None
        # Push is best-effort and outside the notification transaction: a push
        # failure can never lose the in-app notification or fail a workflow.
        if self._push is not None:
            try:
                async with self._db.transaction() as conn:
                    await self._push.enqueue(conn, notification)
            except Exception:
                logger.warning("push enqueue failed")
        return notification.id

    async def list(self, user_id: UUID, *, limit: int, offset: int, unread_only: bool = False):
        async with self._db.connection() as conn:
            return await notifications.list_page(
                conn, user_id, limit=limit, offset=offset, unread_only=unread_only
            )

    async def get(self, user_id: UUID, notification_id: UUID):
        async with self._db.connection() as conn:
            record = await notifications.get(conn, user_id, notification_id)
        if record is None:
            raise not_found("Notification")
        return record

    async def mark_read(self, user_id: UUID, notification_id: UUID):
        async with self._db.connection() as conn:
            record = await notifications.mark_read(conn, user_id, notification_id)
        if record is None:
            raise not_found("Notification")
        return record

    async def mark_all_read(self, user_id: UUID) -> int:
        async with self._db.connection() as conn:
            return await notifications.mark_all_read(conn, user_id)

    async def preferences(self, user_id: UUID):
        from app.repositories import notification_preferences

        async with self._db.connection() as conn:
            return await notification_preferences.get(conn, user_id)

    async def update_preferences(self, user_id: UUID, payload):
        from app.repositories import notification_preferences

        async with self._db.connection() as conn:
            return await notification_preferences.update(conn, user_id, payload)
