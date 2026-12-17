"""Append-only tool audit log.

The database rejects UPDATE/DELETE (privileges + trigger); this module only
appends. No raw arguments, results or secrets are written.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg


async def append(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    execution_id: UUID | None,
    request_id: UUID,
    tool_id: str,
    tool_version: str,
    argument_hash: str,
    permission_decision: str,
    approval_required: bool,
    status: str,
    started_at: datetime,
    error_category: str | None = None,
    finished_at: datetime | None = None,
    duration_ms: int | None = None,
    result_metadata: dict[str, Any] | None = None,
) -> UUID:
    return await conn.fetchval(
        """
        insert into public.tool_audit_logs
            (user_id, execution_id, request_id, tool_id, tool_version,
             argument_hash, permission_decision, approval_required, status,
             error_category, started_at, finished_at, duration_ms,
             result_metadata)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
        returning id
        """,
        user_id,
        execution_id,
        request_id,
        tool_id,
        tool_version,
        argument_hash,
        permission_decision,
        approval_required,
        status,
        error_category,
        started_at,
        finished_at,
        duration_ms,
        result_metadata,
    )
