"""Tool permission repository. Every query is scoped by user id."""

from datetime import datetime
from uuid import UUID

import asyncpg

from app.tools.base import ToolPermissionDecision, ToolPermissionRecord

_COLUMNS = "tool_id, decision, expires_at, revoked_at, updated_at"


def _to_record(row: asyncpg.Record) -> ToolPermissionRecord:
    return ToolPermissionRecord(
        tool_id=row["tool_id"],
        decision=ToolPermissionDecision(row["decision"]),
        expires_at=row["expires_at"],
        revoked_at=row["revoked_at"],
        updated_at=row["updated_at"],
    )


async def get(conn: asyncpg.Connection, user_id: UUID, tool_id: str) -> ToolPermissionRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.tool_permissions
         where user_id = $1 and tool_id = $2
        """,
        user_id,
        tool_id,
    )
    return _to_record(row) if row else None


async def list_for_user(conn: asyncpg.Connection, user_id: UUID) -> list[ToolPermissionRecord]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.tool_permissions
         where user_id = $1
         order by tool_id
        """,
        user_id,
    )
    return [_to_record(row) for row in rows]


async def upsert(
    conn: asyncpg.Connection,
    user_id: UUID,
    tool_id: str,
    decision: ToolPermissionDecision,
    *,
    expires_at: datetime | None = None,
) -> ToolPermissionRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.tool_permissions (user_id, tool_id, decision, expires_at)
        values ($1, $2, $3, $4)
        on conflict (user_id, tool_id) do update
           set decision   = excluded.decision,
               expires_at = excluded.expires_at,
               revoked_at = null
        returning {_COLUMNS}
        """,
        user_id,
        tool_id,
        decision.value,
        expires_at,
    )
    return _to_record(row)


async def revoke(conn: asyncpg.Connection, user_id: UUID, tool_id: str) -> bool:
    row = await conn.fetchval(
        """
        update public.tool_permissions
           set revoked_at = coalesce(revoked_at, now())
         where user_id = $1 and tool_id = $2
        returning id
        """,
        user_id,
        tool_id,
    )
    return row is not None
