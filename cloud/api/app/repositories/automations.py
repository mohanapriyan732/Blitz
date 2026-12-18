"""Automation repository. Every query is scoped by the verified user id."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class AutomationRecord:
    id: UUID
    user_id: UUID
    workflow_id: UUID
    title: str
    description: str
    kind: str
    schedule: dict[str, Any]
    timezone: str
    status: str
    misfire_policy: str
    max_catch_up: int
    next_run_at: datetime | None
    last_run_at: datetime | None
    ends_at: datetime | None
    created_at: datetime
    updated_at: datetime


_COLUMNS = (
    "id, user_id, workflow_id, title, description, kind, schedule, timezone, "
    "status, misfire_policy, max_catch_up, next_run_at, last_run_at, ends_at, "
    "created_at, updated_at"
)


def _record(row: asyncpg.Record) -> AutomationRecord:
    return AutomationRecord(
        id=row["id"],
        user_id=row["user_id"],
        workflow_id=row["workflow_id"],
        title=row["title"],
        description=row["description"],
        kind=row["kind"],
        schedule=row["schedule"],
        timezone=row["timezone"],
        status=row["status"],
        misfire_policy=row["misfire_policy"],
        max_catch_up=row["max_catch_up"],
        next_run_at=row["next_run_at"],
        last_run_at=row["last_run_at"],
        ends_at=row["ends_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    workflow_id: UUID,
    title: str,
    description: str,
    kind: str,
    schedule: dict[str, Any],
    timezone: str,
    misfire_policy: str,
    max_catch_up: int,
    next_run_at: datetime,
    ends_at: datetime | None,
) -> AutomationRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.automations
            (user_id, workflow_id, title, description, kind, schedule, timezone,
             misfire_policy, max_catch_up, next_run_at, ends_at)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        returning {_COLUMNS}
        """,
        user_id,
        workflow_id,
        title,
        description,
        kind,
        schedule,
        timezone,
        misfire_policy,
        max_catch_up,
        next_run_at,
        ends_at,
    )
    return _record(row)


async def get(
    conn: asyncpg.Connection, user_id: UUID, automation_id: UUID
) -> AutomationRecord | None:
    row = await conn.fetchrow(
        f"select {_COLUMNS} from public.automations where id = $1 and user_id = $2",
        automation_id,
        user_id,
    )
    return _record(row) if row else None


async def list_page(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[AutomationRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS} from public.automations
         where user_id = $1
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_record(row) for row in rows[:limit]], len(rows) > limit


async def set_status(
    conn: asyncpg.Connection,
    user_id: UUID,
    automation_id: UUID,
    status: str,
    *,
    expected: str | None = None,
) -> bool:
    row = await conn.fetchval(
        """
        update public.automations
           set status = $3
         where id = $1 and user_id = $2 and status <> $3
           and ($4::text is null or status = $4)
        returning id
        """,
        automation_id,
        user_id,
        status,
        expected,
    )
    return row is not None


async def set_schedule(
    conn: asyncpg.Connection,
    user_id: UUID,
    automation_id: UUID,
    *,
    schedule: dict[str, Any],
    timezone: str,
    misfire_policy: str,
    max_catch_up: int,
    next_run_at: datetime,
) -> bool:
    row = await conn.fetchval(
        """
        update public.automations
           set schedule = $3, timezone = $4, misfire_policy = $5,
               max_catch_up = $6, next_run_at = $7
         where id = $1 and user_id = $2 and status in ('active', 'paused')
        returning id
        """,
        automation_id,
        user_id,
        schedule,
        timezone,
        misfire_policy,
        max_catch_up,
        next_run_at,
    )
    return row is not None


async def mark_run(
    conn: asyncpg.Connection,
    automation_id: UUID,
    *,
    last_run_at: datetime,
    next_run_at: datetime | None,
    status: str | None = None,
) -> None:
    await conn.execute(
        """
        update public.automations
           set last_run_at = $2, next_run_at = $3,
               status = coalesce($4, status)
         where id = $1
        """,
        automation_id,
        last_run_at,
        next_run_at,
        status,
    )


async def claim_due(
    conn: asyncpg.Connection, *, limit: int, lease_seconds: int = 900
) -> list[AutomationRecord]:
    """Atomically claim due automations with SKIP LOCKED.

    A run claimed by a crashed dispatcher is recovered once its lease
    (``updated_at + lease_seconds``) expires.
    """
    rows = await conn.fetch(
        f"""
        with due as (
            select id from public.automations
             where (
                    status = 'active'
                    or (status = 'running'
                        and updated_at < now() - $2 * interval '1 second')
                   )
               and next_run_at is not null
               and next_run_at <= now()
               and (ends_at is null or ends_at > now())
             order by next_run_at
             for update skip locked
             limit $1
        )
        update public.automations a
           set status = 'running', updated_at = now()
          from due
         where a.id = due.id
        returning {_COLUMNS.replace("id, user_id", "a.id, a.user_id")}
        """,
        limit,
        lease_seconds,
    )
    return [_record(row) for row in rows]
