"""Notification repository (user-scoped; write path is service-only)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class NotificationRecord:
    id: UUID
    user_id: UUID
    type: str
    title: str
    body: str
    workflow_id: UUID | None
    workflow_execution_id: UUID | None
    automation_id: UUID | None
    approval_id: UUID | None
    read_at: datetime | None
    created_at: datetime


_COLUMNS = (
    "id, user_id, type, title, body, workflow_id, workflow_execution_id, "
    "automation_id, approval_id, read_at, created_at"
)


def _record(row: asyncpg.Record) -> NotificationRecord:
    return NotificationRecord(
        id=row["id"],
        user_id=row["user_id"],
        type=row["type"],
        title=row["title"],
        body=row["body"],
        workflow_id=row["workflow_id"],
        workflow_execution_id=row["workflow_execution_id"],
        automation_id=row["automation_id"],
        approval_id=row["approval_id"],
        read_at=row["read_at"],
        created_at=row["created_at"],
    )


async def create(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    type: str,
    title: str,
    body: str,
    workflow_id: UUID | None = None,
    workflow_execution_id: UUID | None = None,
    automation_id: UUID | None = None,
    approval_id: UUID | None = None,
) -> NotificationRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.notifications
            (user_id, type, title, body, workflow_id, workflow_execution_id,
             automation_id, approval_id)
        values ($1, $2, $3, $4, $5, $6, $7, $8)
        returning {_COLUMNS}
        """,
        user_id,
        type,
        title,
        body,
        workflow_id,
        workflow_execution_id,
        automation_id,
        approval_id,
    )
    return _record(row)


async def dedupe_event(
    conn: asyncpg.Connection, *, event_key: str, user_id: UUID, notification_id: UUID
) -> bool:
    row = await conn.fetchval(
        """
        insert into public.notification_events (event_key, user_id, notification_id)
        values ($1, $2, $3)
        on conflict (event_key, user_id) do nothing
        returning event_key
        """,
        event_key,
        user_id,
        notification_id,
    )
    return row is not None


async def get(
    conn: asyncpg.Connection, user_id: UUID, notification_id: UUID
) -> NotificationRecord | None:
    row = await conn.fetchrow(
        f"select {_COLUMNS} from public.notifications where id = $1 and user_id = $2",
        notification_id,
        user_id,
    )
    return _record(row) if row else None


async def list_page(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    limit: int,
    offset: int,
    unread_only: bool = False,
) -> tuple[list[NotificationRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS} from public.notifications
         where user_id = $1 and ($4::boolean = false or read_at is null)
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
        unread_only,
    )
    return [_record(row) for row in rows[:limit]], len(rows) > limit


async def mark_read(
    conn: asyncpg.Connection, user_id: UUID, notification_id: UUID
) -> NotificationRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.notifications
           set read_at = now()
         where id = $1 and user_id = $2 and read_at is null
        returning {_COLUMNS}
        """,
        notification_id,
        user_id,
    )
    return _record(row) if row else None


async def mark_all_read(conn: asyncpg.Connection, user_id: UUID) -> int:
    result = await conn.execute(
        """
        update public.notifications
           set read_at = now()
         where user_id = $1 and read_at is null
        """,
        user_id,
    )
    return int(result.split()[-1])
