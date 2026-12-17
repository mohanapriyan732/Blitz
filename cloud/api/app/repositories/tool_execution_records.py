"""Durable tool execution records.

The row is the source of truth for an execution - never process memory. Raw
arguments are not stored, only their canonical hash.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class ToolExecutionRecord:
    id: UUID
    user_id: UUID
    request_id: UUID
    tool_id: str
    tool_version: str
    idempotency_key: str | None
    argument_hash: str
    permission_decision: str
    approval_required: bool
    status: str
    error_category: str | None
    result: dict[str, Any] | None
    result_metadata: dict[str, Any] | None
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None
    created_at: datetime


_COLUMNS = (
    "id, user_id, request_id, tool_id, tool_version, idempotency_key, "
    "argument_hash, permission_decision, approval_required, status, "
    "error_category, result, result_metadata, started_at, finished_at, "
    "duration_ms, created_at"
)


def _to_record(row: asyncpg.Record) -> ToolExecutionRecord:
    return ToolExecutionRecord(
        id=row["id"],
        user_id=row["user_id"],
        request_id=row["request_id"],
        tool_id=row["tool_id"],
        tool_version=row["tool_version"],
        idempotency_key=row["idempotency_key"],
        argument_hash=row["argument_hash"],
        permission_decision=row["permission_decision"],
        approval_required=row["approval_required"],
        status=row["status"],
        error_category=row["error_category"],
        result=row["result"],
        result_metadata=row["result_metadata"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        duration_ms=row["duration_ms"],
        created_at=row["created_at"],
    )


async def create(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    request_id: UUID,
    tool_id: str,
    tool_version: str,
    idempotency_key: str | None,
    argument_hash: str,
    permission_decision: str,
    approval_required: bool,
    status: str,
    started_at: datetime,
    error_category: str | None = None,
    result: dict[str, Any] | None = None,
    result_metadata: dict[str, Any] | None = None,
    finished_at: datetime | None = None,
    duration_ms: int | None = None,
) -> UUID:
    return await conn.fetchval(
        """
        insert into public.tool_execution_records
            (user_id, request_id, tool_id, tool_version, idempotency_key,
             argument_hash, permission_decision, approval_required, status,
             error_category, result, result_metadata, started_at, finished_at,
             duration_ms)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
        returning id
        """,
        user_id,
        request_id,
        tool_id,
        tool_version,
        idempotency_key,
        argument_hash,
        permission_decision,
        approval_required,
        status,
        error_category,
        result,
        result_metadata,
        started_at,
        finished_at,
        duration_ms,
    )


async def finalize(
    conn: asyncpg.Connection,
    execution_id: UUID,
    *,
    user_id: UUID,
    status: str,
    error_category: str | None,
    result: dict[str, Any] | None,
    result_metadata: dict[str, Any] | None,
    duration_ms: int | None,
    finished_at: datetime,
) -> bool:
    row = await conn.fetchval(
        """
        update public.tool_execution_records
           set status = $3,
               error_category = $4,
               result = $5,
               result_metadata = $6,
               duration_ms = $7,
               finished_at = $8
         where id = $1 and user_id = $2 and status = 'running'
        returning id
        """,
        execution_id,
        user_id,
        status,
        error_category,
        result,
        result_metadata,
        duration_ms,
        finished_at,
    )
    return row is not None


async def get(
    conn: asyncpg.Connection, user_id: UUID, execution_id: UUID
) -> ToolExecutionRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.tool_execution_records
         where id = $1 and user_id = $2
        """,
        execution_id,
        user_id,
    )
    return _to_record(row) if row else None


async def get_by_idempotency_key(
    conn: asyncpg.Connection, user_id: UUID, idempotency_key: str
) -> ToolExecutionRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.tool_execution_records
         where user_id = $1 and idempotency_key = $2
        """,
        user_id,
        idempotency_key,
    )
    return _to_record(row) if row else None


async def list_page(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[ToolExecutionRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.tool_execution_records
         where user_id = $1
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_to_record(row) for row in rows[:limit]], len(rows) > limit


async def count_recent(
    conn: asyncpg.Connection, user_id: UUID, tool_id: str, *, since: datetime
) -> int:
    """Executions that actually ran (denials do not consume the budget)."""
    return await conn.fetchval(
        """
        select count(*)
          from public.tool_execution_records
         where user_id = $1
           and tool_id = $2
           and started_at >= $3
           and status not in ('denied', 'approval_required')
        """,
        user_id,
        tool_id,
        since,
    )
