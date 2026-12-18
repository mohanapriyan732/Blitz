"""Workflow definition and step repository. Every query is user-scoped."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg

from app.workflows.state import StepStatus


@dataclass(frozen=True)
class WorkflowRecord:
    id: UUID
    user_id: UUID
    title: str
    description: str
    status: str
    plan: dict[str, Any]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class WorkflowStepRecord:
    id: UUID
    workflow_id: UUID
    user_id: UUID
    sequence_number: int
    tool_id: str
    tool_version: str
    arguments: dict[str, Any]
    argument_hash: str
    depends_on: list[int]
    requires_approval: bool
    status: str
    attempt_count: int
    max_attempts: int
    next_retry_at: datetime | None
    last_error_category: str | None
    created_at: datetime
    updated_at: datetime


_WORKFLOW_COLUMNS = "id, user_id, title, description, status, plan, created_at, updated_at"
_STEP_COLUMNS = (
    "id, workflow_id, user_id, sequence_number, tool_id, tool_version, "
    "arguments, argument_hash, depends_on, requires_approval, status, "
    "attempt_count, max_attempts, next_retry_at, last_error_category, "
    "created_at, updated_at"
)


def _workflow(row: asyncpg.Record) -> WorkflowRecord:
    return WorkflowRecord(
        id=row["id"],
        user_id=row["user_id"],
        title=row["title"],
        description=row["description"],
        status=row["status"],
        plan=row["plan"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _step(row: asyncpg.Record) -> WorkflowStepRecord:
    return WorkflowStepRecord(
        id=row["id"],
        workflow_id=row["workflow_id"],
        user_id=row["user_id"],
        sequence_number=row["sequence_number"],
        tool_id=row["tool_id"],
        tool_version=row["tool_version"],
        arguments=row["arguments"],
        argument_hash=row["argument_hash"],
        depends_on=list(row["depends_on"]),
        requires_approval=row["requires_approval"],
        status=row["status"],
        attempt_count=row["attempt_count"],
        max_attempts=row["max_attempts"],
        next_retry_at=row["next_retry_at"],
        last_error_category=row["last_error_category"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create_with_steps(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    title: str,
    description: str,
    plan: dict[str, Any],
    steps: list[dict[str, Any]],
) -> tuple[WorkflowRecord, list[WorkflowStepRecord]]:
    workflow_row = await conn.fetchrow(
        f"""
        insert into public.workflows (user_id, title, description, status, plan)
        values ($1, $2, $3, 'ready', $4)
        returning {_WORKFLOW_COLUMNS}
        """,
        user_id,
        title,
        description,
        plan,
    )
    workflow = _workflow(workflow_row)
    created_steps = []
    for step in steps:
        row = await conn.fetchrow(
            f"""
            insert into public.workflow_steps
                (workflow_id, user_id, sequence_number, tool_id, tool_version,
                 arguments, argument_hash, depends_on, requires_approval,
                 status, max_attempts)
            values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
            returning {_STEP_COLUMNS}
            """,
            workflow.id,
            user_id,
            step["sequence_number"],
            step["tool_id"],
            step["tool_version"],
            step["arguments"],
            step["argument_hash"],
            step["depends_on"],
            step["requires_approval"],
            StepStatus.READY if not step["depends_on"] else StepStatus.PENDING,
            step["max_attempts"],
        )
        created_steps.append(_step(row))
    return workflow, created_steps


async def get(conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID) -> WorkflowRecord | None:
    row = await conn.fetchrow(
        f"select {_WORKFLOW_COLUMNS} from public.workflows where id = $1 and user_id = $2",
        workflow_id,
        user_id,
    )
    return _workflow(row) if row else None


async def list_page(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[WorkflowRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_WORKFLOW_COLUMNS}
          from public.workflows
         where user_id = $1
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_workflow(row) for row in rows[:limit]], len(rows) > limit


async def set_status(
    conn: asyncpg.Connection,
    user_id: UUID,
    workflow_id: UUID,
    target: str,
    *,
    expected: tuple[str, ...] | None = None,
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflows
           set status = $3
         where id = $1 and user_id = $2
           and ($4::text[] is null or status = any($4::text[]))
        returning id
        """,
        workflow_id,
        user_id,
        target,
        list(expected) if expected else None,
    )
    return row is not None


async def get_steps(
    conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID
) -> list[WorkflowStepRecord]:
    rows = await conn.fetch(
        f"""
        select {_STEP_COLUMNS}
          from public.workflow_steps
         where workflow_id = $1 and user_id = $2
         order by sequence_number
        """,
        workflow_id,
        user_id,
    )
    return [_step(row) for row in rows]


async def get_step(
    conn: asyncpg.Connection, user_id: UUID, step_id: UUID
) -> WorkflowStepRecord | None:
    row = await conn.fetchrow(
        f"select {_STEP_COLUMNS} from public.workflow_steps where id = $1 and user_id = $2",
        step_id,
        user_id,
    )
    return _step(row) if row else None


async def next_eligible_step(
    conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID
) -> WorkflowStepRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_STEP_COLUMNS}
          from public.workflow_steps
         where workflow_id = $1 and user_id = $2
           and status in ('ready', 'retry_wait')
           and (next_retry_at is null or next_retry_at <= now())
         order by sequence_number
         limit 1
        """,
        workflow_id,
        user_id,
    )
    return _step(row) if row else None


async def begin_step(conn: asyncpg.Connection, user_id: UUID, step_id: UUID) -> int | None:
    """ready/retry_wait -> running, incrementing the attempt counter."""
    return await conn.fetchval(
        """
        update public.workflow_steps
           set status = 'running',
               attempt_count = attempt_count + 1,
               next_retry_at = null
         where id = $1 and user_id = $2
           and status in ('ready', 'retry_wait')
        returning attempt_count
        """,
        step_id,
        user_id,
    )


async def complete_step(conn: asyncpg.Connection, user_id: UUID, step_id: UUID) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_steps
           set status = 'completed', last_error_category = null
         where id = $1 and user_id = $2 and status = 'running'
        returning id
        """,
        step_id,
        user_id,
    )
    return row is not None


async def schedule_retry(
    conn: asyncpg.Connection,
    user_id: UUID,
    step_id: UUID,
    *,
    next_retry_at: datetime,
    error_category: str,
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_steps
           set status = 'retry_wait',
               next_retry_at = $3,
               last_error_category = $4
         where id = $1 and user_id = $2 and status = 'running'
        returning id
        """,
        step_id,
        user_id,
        next_retry_at,
        error_category,
    )
    return row is not None


async def fail_step(
    conn: asyncpg.Connection, user_id: UUID, step_id: UUID, error_category: str
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_steps
           set status = 'failed', last_error_category = $3
         where id = $1 and user_id = $2 and status in ('running', 'waiting_approval', 'retry_wait')
        returning id
        """,
        step_id,
        user_id,
        error_category,
    )
    return row is not None


async def set_step_status(
    conn: asyncpg.Connection,
    user_id: UUID,
    step_id: UUID,
    target: str,
    *,
    expected: tuple[str, ...],
) -> bool:
    row = await conn.fetchval(
        """
        update public.workflow_steps
           set status = $3
         where id = $1 and user_id = $2 and status = any($4::text[])
        returning id
        """,
        step_id,
        user_id,
        target,
        list(expected),
    )
    return row is not None


async def mark_dependents_ready(conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID) -> int:
    result = await conn.execute(
        """
        update public.workflow_steps s
           set status = 'ready'
         where s.workflow_id = $1
           and s.user_id = $2
           and s.status = 'pending'
           and not exists (
             select 1
               from unnest(s.depends_on) as dep(seq)
               left join public.workflow_steps d
                 on d.workflow_id = s.workflow_id
                and d.sequence_number = dep.seq
              where d.id is null or d.status <> 'completed'
           )
        """,
        workflow_id,
        user_id,
    )
    return int(result.split()[-1])


async def count_unfinished_steps(conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID) -> int:
    return await conn.fetchval(
        """
        select count(*)
          from public.workflow_steps
         where workflow_id = $1 and user_id = $2 and status <> 'completed'
        """,
        workflow_id,
        user_id,
    )


async def cancel_open_steps(conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID) -> int:
    result = await conn.execute(
        """
        update public.workflow_steps
           set status = 'cancelled'
         where workflow_id = $1 and user_id = $2
           and status in ('pending', 'ready', 'retry_wait', 'waiting_approval')
        """,
        workflow_id,
        user_id,
    )
    return int(result.split()[-1])


async def status_counts(
    conn: asyncpg.Connection, user_id: UUID, workflow_id: UUID
) -> dict[str, int]:
    rows = await conn.fetch(
        """
        select status, count(*)::int as count
          from public.workflow_steps
         where workflow_id = $1 and user_id = $2
         group by status
        """,
        workflow_id,
        user_id,
    )
    return {row["status"]: row["count"] for row in rows}


async def clone_workflow_instance(
    conn: asyncpg.Connection, user_id: UUID, source_id: UUID
) -> WorkflowRecord | None:
    """Clone a workflow definition into a fresh instance for a scheduled run."""
    source = await get(conn, user_id, source_id)
    if source is None:
        return None
    steps = await get_steps(conn, user_id, source_id)
    instance, _ = await create_with_steps(
        conn,
        user_id,
        title=source.title,
        description=source.description,
        plan=source.plan,
        steps=[
            {
                "sequence_number": step.sequence_number,
                "tool_id": step.tool_id,
                "tool_version": step.tool_version,
                "arguments": step.arguments,
                "argument_hash": step.argument_hash,
                "depends_on": step.depends_on,
                "requires_approval": step.requires_approval,
                "max_attempts": step.max_attempts,
            }
            for step in steps
        ],
    )
    return instance
