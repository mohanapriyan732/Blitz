"""Scheduled occurrence repository (idempotency + claim)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class OccurrenceRecord:
    id: UUID
    automation_id: UUID
    user_id: UUID
    occurrence_at: datetime
    run_at: datetime
    status: str
    idempotency_key: str
    workflow_execution_id: UUID | None
    lease_owner: str | None
    lease_expires_at: datetime | None
    error_category: str | None
    created_at: datetime
    updated_at: datetime


_COLUMNS = (
    "id, automation_id, user_id, occurrence_at, run_at, status, "
    "idempotency_key, workflow_execution_id, lease_owner, lease_expires_at, "
    "error_category, created_at, updated_at"
)


def _record(row: asyncpg.Record) -> OccurrenceRecord:
    return OccurrenceRecord(
        id=row["id"],
        automation_id=row["automation_id"],
        user_id=row["user_id"],
        occurrence_at=row["occurrence_at"],
        run_at=row["run_at"],
        status=row["status"],
        idempotency_key=row["idempotency_key"],
        workflow_execution_id=row["workflow_execution_id"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
        error_category=row["error_category"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def insert(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    automation_id: UUID,
    occurrence_at: datetime,
    status: str,
) -> OccurrenceRecord | None:
    """Insert one occurrence; duplicate (automation, time) returns None."""
    key = f"schedule:{automation_id}:{occurrence_at.isoformat()}"
    row = await conn.fetchrow(
        f"""
        insert into public.scheduled_occurrences
            (automation_id, user_id, occurrence_at, run_at, status, idempotency_key)
        values ($1, $2, $3, $3, $4, $5)
        on conflict (automation_id, occurrence_at) do nothing
        returning {_COLUMNS}
        """,
        automation_id,
        user_id,
        occurrence_at,
        status,
        key,
    )
    return _record(row) if row else None


async def get_by_idempotency_key(
    conn: asyncpg.Connection, user_id: UUID, key: str
) -> OccurrenceRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS} from public.scheduled_occurrences
         where user_id = $1 and idempotency_key = $2
        """,
        user_id,
        key,
    )
    return _record(row) if row else None


async def claim_next(
    conn: asyncpg.Connection, *, worker_id: str, limit: int, lease_seconds: int
) -> list[OccurrenceRecord]:
    rows = await conn.fetch(
        f"""
        with due as (
            select id from public.scheduled_occurrences
             where status = 'pending' and run_at <= now()
             order by run_at
             for update skip locked
             limit $1
        )
        update public.scheduled_occurrences o
           set status = 'claimed',
               lease_owner = $2,
               lease_expires_at = now() + $3 * interval '1 second'
          from due
         where o.id = due.id
        returning {_COLUMNS.replace("id, automation_id", "o.id, o.automation_id")}
        """,
        limit,
        worker_id,
        lease_seconds,
    )
    return [_record(row) for row in rows]


async def attach_execution(
    conn: asyncpg.Connection, occurrence_id: UUID, execution_id: UUID
) -> None:
    await conn.execute(
        """
        update public.scheduled_occurrences
           set status = 'dispatched', workflow_execution_id = $2,
               lease_owner = null, lease_expires_at = null
         where id = $1
        """,
        occurrence_id,
        execution_id,
    )


async def expire_stale_claims(conn: asyncpg.Connection) -> int:
    """Re-queue stale claimed rows; safe under concurrent dispatchers."""
    result = await conn.execute(
        """
        update public.scheduled_occurrences
           set status = 'pending', lease_owner = null, lease_expires_at = null
         where status = 'claimed'
           and lease_expires_at is not null
           and lease_expires_at < now()
        """
    )
    return int(result.split()[-1])


async def list_for_automation(
    conn: asyncpg.Connection,
    user_id: UUID,
    automation_id: UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[OccurrenceRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS} from public.scheduled_occurrences
         where user_id = $1 and automation_id = $2
         order by occurrence_at desc
         limit $3 offset $4
        """,
        user_id,
        automation_id,
        limit + 1,
        offset,
    )
    return [_record(row) for row in rows[:limit]], len(rows) > limit
