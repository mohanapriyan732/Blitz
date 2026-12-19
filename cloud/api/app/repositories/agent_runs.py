"""Durable agent-run state machine. Every query is owner-scoped.

Claiming uses a fenced lease (token + expiry) so two ticks never advance the
same run and a stale worker cannot overwrite a newer one.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class AgentRunRecord:
    id: UUID
    user_id: UUID
    request: str
    status: str
    graph: list[Any]
    checkpoint: dict[str, Any]
    result: dict[str, Any] | None
    max_calls: int
    calls_used: int
    output_tokens_used: int
    lease_token: UUID | None
    lease_expires_at: datetime | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class AgentStepRecord:
    id: UUID
    run_id: UUID
    user_id: UUID
    sequence: int
    role: str
    status: str
    output: dict[str, Any] | None
    tool_results: list[Any]
    output_tokens: int
    latency_ms: int | None
    error: str | None
    created_at: datetime


_RUN_COLUMNS = (
    "id, user_id, request, status, graph, checkpoint, result, max_calls, "
    "calls_used, output_tokens_used, lease_token, lease_expires_at, error, "
    "created_at, updated_at, finished_at"
)
_STEP_COLUMNS = (
    "id, run_id, user_id, sequence, role, status, output, tool_results, "
    "output_tokens, latency_ms, error, created_at"
)
_RUN_COLUMNS_ALIASED = ", ".join(f"r.{column.strip()}" for column in _RUN_COLUMNS.split(","))


def _run(row: asyncpg.Record) -> AgentRunRecord:
    return AgentRunRecord(
        id=row["id"],
        user_id=row["user_id"],
        request=row["request"],
        status=row["status"],
        graph=list(row["graph"] or []),
        checkpoint=dict(row["checkpoint"] or {}),
        result=row["result"],
        max_calls=row["max_calls"],
        calls_used=row["calls_used"],
        output_tokens_used=row["output_tokens_used"],
        lease_token=row["lease_token"],
        lease_expires_at=row["lease_expires_at"],
        error=row["error"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


def _step(row: asyncpg.Record) -> AgentStepRecord:
    return AgentStepRecord(
        id=row["id"],
        run_id=row["run_id"],
        user_id=row["user_id"],
        sequence=row["sequence"],
        role=row["role"],
        status=row["status"],
        output=row["output"],
        tool_results=list(row["tool_results"] or []),
        output_tokens=row["output_tokens"],
        latency_ms=row["latency_ms"],
        error=row["error"],
        created_at=row["created_at"],
    )


async def create(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    request: str,
    graph: list[str],
    max_calls: int,
) -> AgentRunRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.agent_runs (user_id, request, graph, max_calls, checkpoint)
        values ($1, $2, $3, $4, '{{"next_index": 0, "context": []}}'::jsonb)
        returning {_RUN_COLUMNS}
        """,
        user_id,
        request,
        graph,
        max_calls,
    )
    return _run(row)


async def get(conn: asyncpg.Connection, user_id: UUID, run_id: UUID) -> AgentRunRecord | None:
    row = await conn.fetchrow(
        f"select {_RUN_COLUMNS} from public.agent_runs where id = $1 and user_id = $2",
        run_id,
        user_id,
    )
    return _run(row) if row else None


async def list_page(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[AgentRunRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_RUN_COLUMNS} from public.agent_runs
         where user_id = $1
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_run(row) for row in rows[:limit]], len(rows) > limit


async def recover_expired(conn: asyncpg.Connection) -> int:
    result = await conn.execute(
        """
        update public.agent_runs
           set status = 'queued', lease_token = null, lease_expires_at = null
         where status = 'running' and lease_expires_at < now()
        """
    )
    return int(result.split()[-1])


async def claim(
    conn: asyncpg.Connection, *, lease_seconds: int, exclude: list[UUID] | None = None
) -> AgentRunRecord | None:
    row = await conn.fetchrow(
        f"""
        with candidate as (
            select id
              from public.agent_runs
             where status in ('queued', 'running')
               and (lease_expires_at is null or lease_expires_at < now())
               and id <> all($2::uuid[])
             order by created_at
             for update skip locked
             limit 1
        )
        update public.agent_runs r
           set status = 'running',
               lease_token = gen_random_uuid(),
               lease_expires_at = now() + make_interval(secs => $1)
          from candidate
         where r.id = candidate.id
        returning {_RUN_COLUMNS_ALIASED}
        """,
        lease_seconds,
        exclude or [],
    )
    return _run(row) if row else None


async def finish(
    conn: asyncpg.Connection,
    user_id: UUID,
    run_id: UUID,
    lease_token: UUID,
    *,
    status: str,
    checkpoint: dict[str, Any],
    calls_used: int,
    output_tokens_used: int,
    result: dict[str, Any] | None = None,
    error: str | None = None,
    terminal: bool = False,
) -> AgentRunRecord | None:
    """Fenced write: a cancelled or re-claimed run is not overwritten."""
    row = await conn.fetchrow(
        f"""
        update public.agent_runs
           set status = $4,
               checkpoint = $5,
               calls_used = $6,
               output_tokens_used = $7,
               result = coalesce($8, result),
               error = $9,
               lease_token = null,
               lease_expires_at = null,
               finished_at = case when $10 then now() else finished_at end
         where id = $1 and user_id = $2 and lease_token = $3 and status = 'running'
        returning {_RUN_COLUMNS}
        """,
        run_id,
        user_id,
        lease_token,
        status,
        checkpoint,
        calls_used,
        output_tokens_used,
        result,
        error,
        terminal,
    )
    return _run(row) if row else None


async def cancel(conn: asyncpg.Connection, user_id: UUID, run_id: UUID) -> AgentRunRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.agent_runs
           set status = 'cancelled', finished_at = now(),
               lease_token = null, lease_expires_at = null
         where id = $1 and user_id = $2
           and status in ('queued', 'running', 'waiting_user')
        returning {_RUN_COLUMNS}
        """,
        run_id,
        user_id,
    )
    return _run(row) if row else None


async def resume(
    conn: asyncpg.Connection, user_id: UUID, run_id: UUID, answer: str
) -> AgentRunRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.agent_runs
           set status = 'queued',
               checkpoint = checkpoint || jsonb_build_object(
                 'user_answers',
                 coalesce(checkpoint -> 'user_answers', '[]'::jsonb) || to_jsonb($3::text)
               )
         where id = $1 and user_id = $2 and status = 'waiting_user'
        returning {_RUN_COLUMNS}
        """,
        run_id,
        user_id,
        answer[:1000],
    )
    return _run(row) if row else None


async def insert_step(
    conn: asyncpg.Connection,
    *,
    run_id: UUID,
    user_id: UUID,
    sequence: int,
    role: str,
    status: str,
    output: dict[str, Any] | None,
    tool_results: list[Any],
    output_tokens: int,
    latency_ms: int | None,
    error: str | None,
) -> AgentStepRecord | None:
    """Unique (run_id, sequence): a repeated advance cannot duplicate a step."""
    row = await conn.fetchrow(
        f"""
        insert into public.agent_steps
            (run_id, user_id, sequence, role, status, output, tool_results,
             output_tokens, latency_ms, error)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
        on conflict (run_id, sequence) do nothing
        returning {_STEP_COLUMNS}
        """,
        run_id,
        user_id,
        sequence,
        role,
        status,
        output,
        tool_results,
        output_tokens,
        latency_ms,
        error,
    )
    return _step(row) if row else None


async def steps(conn: asyncpg.Connection, user_id: UUID, run_id: UUID) -> list[AgentStepRecord]:
    rows = await conn.fetch(
        f"""
        select {_STEP_COLUMNS} from public.agent_steps
         where run_id = $1 and user_id = $2
         order by sequence
        """,
        run_id,
        user_id,
    )
    return [_step(row) for row in rows]
