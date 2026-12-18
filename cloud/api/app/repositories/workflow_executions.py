"""Workflow execution and step-attempt repository.

Claiming uses ``FOR UPDATE SKIP LOCKED``; completion is fenced by the lease
token so a stale worker can never overwrite a newer worker's result.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class WorkflowExecutionRecord:
    id: UUID
    workflow_id: UUID
    user_id: UUID
    status: str
    current_step_sequence: int | None
    checkpoint: dict[str, Any]
    failure: dict[str, Any] | None
    retry_count: int
    lease_owner: str | None
    lease_token: UUID | None
    lease_expires_at: datetime | None
    claimed_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StepExecutionRecord:
    id: UUID
    workflow_execution_id: UUID
    workflow_step_id: UUID
    user_id: UUID
    attempt_number: int
    idempotency_key: str
    status: str
    lease_owner: str | None
    lease_token: UUID | None
    lease_expires_at: datetime | None
    claimed_at: datetime
    tool_execution_id: UUID | None
    error_category: str | None
    result_metadata: dict[str, Any] | None
    started_at: datetime
    finished_at: datetime | None
    created_at: datetime


_EXEC_COLUMNS = (
    "id, workflow_id, user_id, status, current_step_sequence, checkpoint, "
    "failure, retry_count, lease_owner, lease_token, lease_expires_at, "
    "claimed_at, started_at, finished_at, created_at, updated_at"
)
_STEP_EXEC_COLUMNS = (
    "id, workflow_execution_id, workflow_step_id, user_id, attempt_number, "
    "idempotency_key, status, lease_owner, lease_token, lease_expires_at, "
    "claimed_at, tool_execution_id, error_category, result_metadata, "
    "started_at, finished_at, created_at"
)

ACTIVE_EXECUTION_STATUSES = ("pending", "running", "waiting_approval", "paused")


def _execution(row: asyncpg.Record) -> WorkflowExecutionRecord:
    return WorkflowExecutionRecord(
        id=row["id"],
        workflow_id=row["workflow_id"],
        user_id=row["user_id"],
        status=row["status"],
        current_step_sequence=row["current_step_sequence"],
        checkpoint=row["checkpoint"],
        failure=row["failure"],
        retry_count=row["retry_count"],
        lease_owner=row["lease_owner"],
        lease_token=row["lease_token"],
        lease_expires_at=row["lease_expires_at"],
        claimed_at=row["claimed_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _step_execution(row: asyncpg.Record) -> StepExecutionRecord:
    return StepExecutionRecord(
        id=row["id"],
        workflow_execution_id=row["workflow_execution_id"],
        workflow_step_id=row["workflow_step_id"],
        user_id=row["user_id"],
        attempt_number=row["attempt_number"],
        idempotency_key=row["idempotency_key"],
        status=row["status"],
        lease_owner=row["lease_owner"],
        lease_token=row["lease_token"],
        lease_expires_at=row["lease_expires_at"],
        claimed_at=row["claimed_at"],
        tool_execution_id=row["tool_execution_id"],
        error_category=row["error_category"],
        result_metadata=row["result_metadata"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        created_at=row["created_at"],
    )


# ---------------------------------------------------------------------------
# Workflow executions
# ---------------------------------------------------------------------------


async def create(
    conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID
) -> WorkflowExecutionRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.workflow_executions
            (workflow_id, user_id, status, started_at, checkpoint)
        values ($1, $2, 'pending', now(), '{{}}'::jsonb)
        returning {_EXEC_COLUMNS}
        """,
        workflow_id,
        user_id,
    )
    return _execution(row)


async def get_active(
    conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID
) -> WorkflowExecutionRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_EXEC_COLUMNS}
          from public.workflow_executions
         where workflow_id = $1 and user_id = $2
           and status = any($3::text[])
         order by created_at desc
         limit 1
        """,
        workflow_id,
        user_id,
        list(ACTIVE_EXECUTION_STATUSES),
    )
    return _execution(row) if row else None


async def get(
    conn: asyncpg.Connection, user_id: UUID, execution_id: UUID
) -> WorkflowExecutionRecord | None:
    row = await conn.fetchrow(
        f"select {_EXEC_COLUMNS} from public.workflow_executions where id = $1 and user_id = $2",
        execution_id,
        user_id,
    )
    return _execution(row) if row else None


async def get_for_update(
    conn: asyncpg.Connection, user_id: UUID, execution_id: UUID
) -> WorkflowExecutionRecord | None:
    """Lock the execution row so recovery and claim cannot interleave."""
    row = await conn.fetchrow(
        f"""
        select {_EXEC_COLUMNS}
          from public.workflow_executions
         where id = $1 and user_id = $2
         for update
        """,
        execution_id,
        user_id,
    )
    return _execution(row) if row else None


async def list_for_workflow(
    conn: asyncpg.Connection,
    user_id: UUID,
    workflow_id: UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[WorkflowExecutionRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_EXEC_COLUMNS}
          from public.workflow_executions
         where workflow_id = $1 and user_id = $2
         order by created_at desc, id desc
         limit $3 offset $4
        """,
        workflow_id,
        user_id,
        limit + 1,
        offset,
    )
    return [_execution(row) for row in rows[:limit]], len(rows) > limit


async def claim_next(
    conn: asyncpg.Connection, worker_id: str, *, lease_seconds: int
) -> WorkflowExecutionRecord | None:
    """Atomically take one runnable execution with a fenced lease.

    Only executions with at least one currently eligible step are claimed.
    """
    row = await conn.fetchrow(
        """
        with candidate as (
            select we.id
              from public.workflow_executions we
             where we.status in ('pending', 'running')
               and (we.lease_expires_at is null or we.lease_expires_at < now())
               and exists (
                 select 1
                   from public.workflow_steps ws
                  where ws.workflow_id = we.workflow_id
                    and ws.status in ('ready', 'retry_wait')
                    and (ws.next_retry_at is null or ws.next_retry_at <= now())
               )
             order by we.created_at
             for update skip locked
             limit 1
        )
        update public.workflow_executions we
           set status = 'running',
               lease_owner = $1,
               lease_token = gen_random_uuid(),
               lease_expires_at = now() + $2 * interval '1 second',
               claimed_at = now(),
               updated_at = now()
          from candidate
         where we.id = candidate.id
        returning we.*
        """,
        worker_id,
        lease_seconds,
    )
    return _execution(row) if row else None


async def extend_lease(
    conn: asyncpg.Connection, execution_id: UUID, lease_token: UUID, *, seconds: int
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_executions
           set lease_expires_at = now() + $3 * interval '1 second'
         where id = $1 and lease_token = $2
        returning id
        """,
        execution_id,
        lease_token,
        seconds,
    )
    return row is not None


async def release(conn: asyncpg.Connection, execution_id: UUID, lease_token: UUID) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_executions
           set lease_owner = null, lease_token = null, lease_expires_at = null
         where id = $1 and lease_token = $2
        returning id
        """,
        execution_id,
        lease_token,
    )
    return row is not None


async def finish(
    conn: asyncpg.Connection,
    execution_id: UUID,
    lease_token: UUID,
    status: str,
    *,
    failure: dict[str, Any] | None = None,
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_executions
           set status = $3,
               failure = $4,
               lease_owner = null, lease_token = null, lease_expires_at = null,
               finished_at = now()
         where id = $1 and lease_token = $2
        returning id
        """,
        execution_id,
        lease_token,
        status,
        failure,
    )
    return row is not None


async def release_with_status(
    conn: asyncpg.Connection, execution_id: UUID, lease_token: UUID, status: str
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_executions
           set status = $3,
               lease_owner = null, lease_token = null, lease_expires_at = null
         where id = $1 and lease_token = $2
        returning id
        """,
        execution_id,
        lease_token,
        status,
    )
    return row is not None


async def set_status(
    conn: asyncpg.Connection,
    user_id: UUID,
    execution_id: UUID,
    target: str,
    *,
    expected: tuple[str, ...] | None = None,
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_executions
           set status = $3
         where id = $1 and user_id = $2
           and ($4::text[] is null or status = any($4::text[]))
        returning id
        """,
        execution_id,
        user_id,
        target,
        list(expected) if expected else None,
    )
    return row is not None


async def clear_expired_lease(conn: asyncpg.Connection, execution_id: UUID) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_executions
           set lease_owner = null, lease_token = null, lease_expires_at = null
         where id = $1
           and lease_expires_at is not null
           and lease_expires_at < now()
        returning id
        """,
        execution_id,
    )
    return row is not None


async def increment_retry(conn: asyncpg.Connection, execution_id: UUID) -> None:
    await conn.execute(
        "update public.workflow_executions set retry_count = retry_count + 1 where id = $1",
        execution_id,
    )


async def cancel(conn: asyncpg.Connection, user_id: UUID, execution_id: UUID) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_executions
           set status = 'cancelled', finished_at = now()
         where id = $1 and user_id = $2
           and status not in ('completed', 'failed', 'cancelled')
        returning id
        """,
        execution_id,
        user_id,
    )
    return row is not None


async def update_checkpoint(
    conn: asyncpg.Connection,
    execution_id: UUID,
    *,
    checkpoint: dict[str, Any],
    current_step_sequence: int | None,
) -> None:
    await conn.execute(
        """
        update public.workflow_executions
           set checkpoint = $2, current_step_sequence = $3
         where id = $1
        """,
        execution_id,
        checkpoint,
        current_step_sequence,
    )


# ---------------------------------------------------------------------------
# Step attempts
# ---------------------------------------------------------------------------


async def create_step_execution(
    conn: asyncpg.Connection,
    *,
    workflow_execution_id: UUID,
    workflow_step_id: UUID,
    user_id: UUID,
    attempt_number: int,
    idempotency_key: str,
    lease_owner: str,
    lease_expires_at: datetime,
) -> StepExecutionRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.step_executions
            (workflow_execution_id, workflow_step_id, user_id, attempt_number,
             idempotency_key, status, lease_owner, lease_token, lease_expires_at)
        values ($1, $2, $3, $4, $5, 'running', $6, gen_random_uuid(), $7)
        returning {_STEP_EXEC_COLUMNS}
        """,
        workflow_execution_id,
        workflow_step_id,
        user_id,
        attempt_number,
        idempotency_key,
        lease_owner,
        lease_expires_at,
    )
    return _step_execution(row)


async def get_step_execution(
    conn: asyncpg.Connection, user_id: UUID, step_execution_id: UUID
) -> StepExecutionRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_STEP_EXEC_COLUMNS}
          from public.step_executions
         where id = $1 and user_id = $2
        """,
        step_execution_id,
        user_id,
    )
    return _step_execution(row) if row else None


async def complete_step_execution(
    conn: asyncpg.Connection,
    step_execution_id: UUID,
    lease_token: UUID,
    *,
    tool_execution_id: UUID | None,
    result_metadata: dict[str, Any] | None = None,
) -> bool:
    row = await conn.fetchval(
        """
        update public.step_executions
           set status = 'completed',
               finished_at = now(),
               tool_execution_id = $3,
               result_metadata = $4
         where id = $1 and lease_token = $2 and status = 'running'
        returning id
        """,
        step_execution_id,
        lease_token,
        tool_execution_id,
        result_metadata,
    )
    return row is not None


async def fail_step_execution(
    conn: asyncpg.Connection,
    step_execution_id: UUID,
    lease_token: UUID,
    *,
    error_category: str,
    tool_execution_id: UUID | None = None,
) -> bool:
    row = await conn.fetchval(
        """
        update public.step_executions
           set status = 'failed',
               finished_at = now(),
               error_category = $3,
               tool_execution_id = coalesce($4, tool_execution_id)
         where id = $1 and lease_token = $2 and status = 'running'
        returning id
        """,
        step_execution_id,
        lease_token,
        error_category,
        tool_execution_id,
    )
    return row is not None


async def find_expired_step_executions(
    conn: asyncpg.Connection, limit: int
) -> list[StepExecutionRecord]:
    """Expired attempts, locked so concurrent recoveries cannot double-handle."""
    rows = await conn.fetch(
        f"""
        select {_STEP_EXEC_COLUMNS}
          from public.step_executions
         where status = 'running'
           and lease_expires_at is not null
           and lease_expires_at < now()
         order by lease_expires_at
         for update skip locked
         limit $1
        """,
        limit,
    )
    return [_step_execution(row) for row in rows]
