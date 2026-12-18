"""Device command repository. Only an authenticated device ack confirms execution."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class DeviceCommandRecord:
    id: UUID
    user_id: UUID
    device_id: UUID
    workflow_execution_id: UUID | None
    tool_id: str
    tool_version: str
    payload: dict
    status: str
    idempotency_key: str
    expires_at: datetime
    delivered_at: datetime | None
    acked_at: datetime | None
    result: dict | None
    error_category: str | None
    created_at: datetime
    updated_at: datetime


_COLUMNS = (
    "id, user_id, device_id, workflow_execution_id, tool_id, tool_version, "
    "payload, status, idempotency_key, expires_at, delivered_at, acked_at, "
    "result, error_category, created_at, updated_at"
)


def _record(row: asyncpg.Record) -> DeviceCommandRecord:
    return DeviceCommandRecord(
        id=row["id"],
        user_id=row["user_id"],
        device_id=row["device_id"],
        workflow_execution_id=row["workflow_execution_id"],
        tool_id=row["tool_id"],
        tool_version=row["tool_version"],
        payload=row["payload"],
        status=row["status"],
        idempotency_key=row["idempotency_key"],
        expires_at=row["expires_at"],
        delivered_at=row["delivered_at"],
        acked_at=row["acked_at"],
        result=row["result"],
        error_category=row["error_category"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    device_id: UUID,
    tool_id: str,
    payload: dict,
    idempotency_key: str,
    expires_at: datetime,
    workflow_execution_id: UUID | None = None,
) -> DeviceCommandRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.device_commands
            (user_id, device_id, tool_id, payload, idempotency_key, expires_at,
             workflow_execution_id)
        values ($1, $2, $3, $4, $5, $6, $7)
        on conflict (user_id, idempotency_key) do nothing
        returning {_COLUMNS}
        """,
        user_id,
        device_id,
        tool_id,
        payload,
        idempotency_key,
        expires_at,
        workflow_execution_id,
    )
    if row is not None:
        return _record(row)
    existing = await conn.fetchrow(
        f"""
        select {_COLUMNS} from public.device_commands
         where user_id = $1 and idempotency_key = $2
        """,
        user_id,
        idempotency_key,
    )
    return _record(existing)


async def get(
    conn: asyncpg.Connection, user_id: UUID, command_id: UUID
) -> DeviceCommandRecord | None:
    row = await conn.fetchrow(
        f"select {_COLUMNS} from public.device_commands where id = $1 and user_id = $2",
        command_id,
        user_id,
    )
    return _record(row) if row else None


async def list_page(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    limit: int,
    offset: int,
    device_id: UUID | None = None,
    status: str | None = None,
) -> tuple[list[DeviceCommandRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS} from public.device_commands
         where user_id = $1
           and ($4::uuid is null or device_id = $4)
           and ($5::text is null or status = $5)
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
        device_id,
        status,
    )
    return [_record(row) for row in rows[:limit]], len(rows) > limit


async def claim(
    conn: asyncpg.Connection, user_id: UUID, command_id: UUID, device_id: UUID
) -> DeviceCommandRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.device_commands
           set status = 'claimed', delivered_at = now()
         where id = $1 and user_id = $2 and device_id = $3
           and status = 'pending' and expires_at > now()
        returning {_COLUMNS}
        """,
        command_id,
        user_id,
        device_id,
    )
    return _record(row) if row else None


async def acknowledge(
    conn: asyncpg.Connection,
    user_id: UUID,
    command_id: UUID,
    device_id: UUID,
    *,
    result: dict | None,
    error_category: str | None,
) -> DeviceCommandRecord | None:
    """Only the owning device ack can confirm execution (single-use)."""
    status = "failed" if error_category else "acked"
    row = await conn.fetchrow(
        f"""
        update public.device_commands
           set status = $4, acked_at = now(), result = $5, error_category = $6
         where id = $1 and user_id = $2 and device_id = $3
           and status in ('pending', 'claimed')
           and expires_at > now()
           and (($6::text is null and $5::jsonb is not null)
                or ($6::text is not null and $5::jsonb is null))
        returning {_COLUMNS}
        """,
        command_id,
        user_id,
        device_id,
        status,
        result,
        error_category,
    )
    return _record(row) if row else None


async def expire_stale(conn: asyncpg.Connection) -> int:
    result = await conn.execute(
        """
        update public.device_commands
           set status = 'expired'
         where status in ('pending', 'claimed') and expires_at <= now()
        """
    )
    return int(result.split()[-1])
