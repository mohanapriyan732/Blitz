"""Approval request repository. Every query is user-scoped.

An approval is bound to one exact action: tool id/version and the canonical
argument hash. Consumption is a single atomic UPDATE.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class ApprovalRecord:
    id: UUID
    user_id: UUID
    workflow_id: UUID
    workflow_execution_id: UUID
    workflow_step_id: UUID
    step_execution_id: UUID | None
    tool_id: str
    tool_version: str
    argument_hash: str
    action_summary: str
    status: str
    expires_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None
    consumed_at: datetime | None
    created_at: datetime
    updated_at: datetime


_COLUMNS = (
    "id, user_id, workflow_id, workflow_execution_id, workflow_step_id, "
    "step_execution_id, tool_id, tool_version, argument_hash, action_summary, "
    "status, expires_at, decided_by, decided_at, consumed_at, created_at, "
    "updated_at"
)


def _record(row: asyncpg.Record) -> ApprovalRecord:
    return ApprovalRecord(
        id=row["id"],
        user_id=row["user_id"],
        workflow_id=row["workflow_id"],
        workflow_execution_id=row["workflow_execution_id"],
        workflow_step_id=row["workflow_step_id"],
        step_execution_id=row["step_execution_id"],
        tool_id=row["tool_id"],
        tool_version=row["tool_version"],
        argument_hash=row["argument_hash"],
        action_summary=row["action_summary"],
        status=row["status"],
        expires_at=row["expires_at"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        consumed_at=row["consumed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    workflow_id: UUID,
    workflow_execution_id: UUID,
    workflow_step_id: UUID,
    step_execution_id: UUID | None,
    tool_id: str,
    tool_version: str,
    argument_hash: str,
    action_summary: str,
    expires_at: datetime,
) -> ApprovalRecord:
    """Create at most one open request per step (idempotent)."""
    row = await conn.fetchrow(
        f"""
        insert into public.approval_requests
            (user_id, workflow_id, workflow_execution_id, workflow_step_id,
             step_execution_id, tool_id, tool_version, argument_hash,
             action_summary, expires_at)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
        on conflict (workflow_step_id) where status = 'pending' do nothing
        returning {_COLUMNS}
        """,
        user_id,
        workflow_id,
        workflow_execution_id,
        workflow_step_id,
        step_execution_id,
        tool_id,
        tool_version,
        argument_hash,
        action_summary,
        expires_at,
    )
    if row is not None:
        return _record(row)
    existing = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.approval_requests
         where workflow_step_id = $1 and user_id = $2 and status = 'pending'
         limit 1
        """,
        workflow_step_id,
        user_id,
    )
    return _record(existing)


async def get(conn: asyncpg.Connection, user_id: UUID, approval_id: UUID) -> ApprovalRecord | None:
    row = await conn.fetchrow(
        f"select {_COLUMNS} from public.approval_requests where id = $1 and user_id = $2",
        approval_id,
        user_id,
    )
    return _record(row) if row else None


async def get_latest_for_step(
    conn: asyncpg.Connection, user_id: UUID, step_id: UUID
) -> ApprovalRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.approval_requests
         where workflow_step_id = $1 and user_id = $2
         order by created_at desc
         limit 1
        """,
        step_id,
        user_id,
    )
    return _record(row) if row else None


async def list_pending(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[ApprovalRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.approval_requests
         where user_id = $1 and status = 'pending' and expires_at > now()
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_record(row) for row in rows[:limit]], len(rows) > limit


async def decide(
    conn: asyncpg.Connection,
    user_id: UUID,
    approval_id: UUID,
    decision: str,
) -> ApprovalRecord | None:
    """pending -> approved/denied. Only the owning human can decide."""
    row = await conn.fetchrow(
        f"""
        update public.approval_requests
           set status = $3, decided_by = $2, decided_at = now()
         where id = $1 and user_id = $2 and status = 'pending' and expires_at > now()
        returning {_COLUMNS}
        """,
        approval_id,
        user_id,
        decision,
    )
    return _record(row) if row else None


async def consume(
    conn: asyncpg.Connection,
    user_id: UUID,
    approval_id: UUID,
    *,
    argument_hash: str,
    step_id: UUID | None = None,
) -> bool:
    """Atomic single-use consumption bound to the exact action."""
    row = await conn.fetchval(
        """
        update public.approval_requests
           set status = 'consumed', consumed_at = now()
         where id = $1 and user_id = $2
           and ($4::uuid is null or workflow_step_id = $4)
           and argument_hash = $3
           and status = 'approved'
           and consumed_at is null
           and expires_at > now()
        returning id
        """,
        approval_id,
        user_id,
        argument_hash,
        step_id,
    )
    return row is not None


async def attach_step_execution(
    conn: asyncpg.Connection, approval_id: UUID, step_execution_id: UUID
) -> None:
    await conn.execute(
        """
        update public.approval_requests
           set step_execution_id = $2
         where id = $1 and step_execution_id is null
        """,
        approval_id,
        step_execution_id,
    )


async def mark_expired(conn: asyncpg.Connection, approval_id: UUID) -> bool:
    row = await conn.fetchval(
        """
        update public.approval_requests
           set status = 'expired'
         where id = $1 and status in ('pending', 'approved')
        returning id
        """,
        approval_id,
    )
    return row is not None


async def expire_stale(conn: asyncpg.Connection) -> int:
    result = await conn.execute(
        """
        update public.approval_requests
           set status = 'expired'
         where status in ('pending', 'approved') and expires_at <= now()
        """
    )
    return int(result.split()[-1])


async def cancel_for_workflow(conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID) -> int:
    result = await conn.execute(
        """
        update public.approval_requests
           set status = 'cancelled'
         where workflow_id = $1 and user_id = $2 and status in ('pending', 'approved')
        """,
        workflow_id,
        user_id,
    )
    return int(result.split()[-1])
