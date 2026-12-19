"""Persisted planning drafts. Always scoped by the JWT-derived owner."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg

_UNSET = object()


@dataclass(frozen=True)
class PlanDraftRecord:
    id: UUID
    user_id: UUID
    request: str
    status: str
    plan: dict[str, Any]
    questions: list[Any]
    answers: list[Any]
    workflow_id: UUID | None
    created_at: datetime
    updated_at: datetime


_COLUMNS = (
    "id, user_id, request, status, plan, questions, answers, workflow_id, created_at, updated_at"
)


def _record(row: asyncpg.Record) -> PlanDraftRecord:
    return PlanDraftRecord(
        id=row["id"],
        user_id=row["user_id"],
        request=row["request"],
        status=row["status"],
        plan=row["plan"],
        questions=list(row["questions"] or []),
        answers=list(row["answers"] or []),
        workflow_id=row["workflow_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    request: str,
    status: str,
    plan: dict[str, Any],
    questions: list[str],
) -> PlanDraftRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.plan_drafts (user_id, request, status, plan, questions)
        values ($1, $2, $3, $4, $5)
        returning {_COLUMNS}
        """,
        user_id,
        request,
        status,
        plan,
        questions,
    )
    return _record(row)


async def get(conn: asyncpg.Connection, user_id: UUID, draft_id: UUID) -> PlanDraftRecord | None:
    row = await conn.fetchrow(
        f"select {_COLUMNS} from public.plan_drafts where id = $1 and user_id = $2",
        draft_id,
        user_id,
    )
    return _record(row) if row else None


async def list_page(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[PlanDraftRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS} from public.plan_drafts
         where user_id = $1
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_record(row) for row in rows[:limit]], len(rows) > limit


async def update(
    conn: asyncpg.Connection,
    user_id: UUID,
    draft_id: UUID,
    *,
    status: object = _UNSET,
    plan: object = _UNSET,
    questions: object = _UNSET,
    answers: object = _UNSET,
) -> PlanDraftRecord | None:
    assignments: list[str] = []
    values: list[object] = [draft_id, user_id]
    for column, value in (
        ("status", status),
        ("plan", plan),
        ("questions", questions),
        ("answers", answers),
    ):
        if value is not _UNSET:
            values.append(value)
            assignments.append(f"{column} = ${len(values)}")
    if not assignments:
        return await get(conn, user_id, draft_id)
    row = await conn.fetchrow(
        f"""
        update public.plan_drafts set {", ".join(assignments)}
         where id = $1 and user_id = $2
        returning {_COLUMNS}
        """,
        *values,
    )
    return _record(row) if row else None


async def claim_workflow(
    conn: asyncpg.Connection, user_id: UUID, draft_id: UUID, workflow_id: UUID
) -> UUID | None:
    """Atomically attach a workflow once; a concurrent execute loses cleanly."""
    return await conn.fetchval(
        """
        update public.plan_drafts set workflow_id = $3
         where id = $1 and user_id = $2 and workflow_id is null
        returning workflow_id
        """,
        draft_id,
        user_id,
        workflow_id,
    )


async def workflow_of(conn: asyncpg.Connection, user_id: UUID, draft_id: UUID) -> UUID | None:
    return await conn.fetchval(
        "select workflow_id from public.plan_drafts where id = $1 and user_id = $2",
        draft_id,
        user_id,
    )
