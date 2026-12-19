"""Project repository. Every query is scoped by the JWT-derived owner."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg

from app.contracts import (
    ProjectCreate,
    ProjectMilestoneCreate,
    ProjectTaskCreate,
    ProjectUpdate,
)


@dataclass(frozen=True)
class ProjectRecord:
    id: UUID
    user_id: UUID
    title: str
    goal: str
    constraints: list[str]
    status: str
    completion_criteria: str
    checkpoint: dict[str, Any]
    verification_note: str | None
    verified_at: datetime | None
    lease_token: UUID | None
    lease_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class MilestoneRecord:
    id: UUID
    project_id: UUID
    user_id: UUID
    title: str
    sequence: int
    status: str
    completion_criteria: str
    completed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class TaskRecord:
    id: UUID
    project_id: UUID
    user_id: UUID
    milestone_id: UUID | None
    title: str
    description: str
    kind: str
    status: str
    depends_on: list[UUID]
    agent_run_id: UUID | None
    workflow_id: UUID | None
    requires_approval: bool
    approved_at: datetime | None
    attempt_count: int
    max_attempts: int
    last_error: str | None
    completion_note: str | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class EventRecord:
    id: UUID
    project_id: UUID
    user_id: UUID
    kind: str
    actor: str
    task_id: UUID | None
    detail: str
    created_at: datetime


_PROJECT_COLUMNS = (
    "id, user_id, title, goal, constraints, status, completion_criteria, "
    "checkpoint, verification_note, verified_at, lease_token, lease_expires_at, "
    "created_at, updated_at, finished_at"
)
_PROJECT_COLUMNS_ALIASED = ", ".join(
    f"p.{column.strip()}" for column in _PROJECT_COLUMNS.split(",")
)
_MILESTONE_COLUMNS = (
    "id, project_id, user_id, title, sequence, status, completion_criteria, "
    "completed_at, created_at"
)
_TASK_COLUMNS = (
    "id, project_id, user_id, milestone_id, title, description, kind, status, "
    "depends_on, agent_run_id, workflow_id, requires_approval, approved_at, "
    "attempt_count, max_attempts, last_error, completion_note, completed_at, "
    "created_at, updated_at"
)
_EVENT_COLUMNS = "id, project_id, user_id, kind, actor, task_id, detail, created_at"


def _project(row: asyncpg.Record) -> ProjectRecord:
    return ProjectRecord(
        id=row["id"],
        user_id=row["user_id"],
        title=row["title"],
        goal=row["goal"],
        constraints=list(row["constraints"] or []),
        status=row["status"],
        completion_criteria=row["completion_criteria"],
        checkpoint=dict(row["checkpoint"] or {}),
        verification_note=row["verification_note"],
        verified_at=row["verified_at"],
        lease_token=row["lease_token"],
        lease_expires_at=row["lease_expires_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


def _milestone(row: asyncpg.Record) -> MilestoneRecord:
    return MilestoneRecord(
        id=row["id"],
        project_id=row["project_id"],
        user_id=row["user_id"],
        title=row["title"],
        sequence=row["sequence"],
        status=row["status"],
        completion_criteria=row["completion_criteria"],
        completed_at=row["completed_at"],
        created_at=row["created_at"],
    )


def _task(row: asyncpg.Record) -> TaskRecord:
    return TaskRecord(
        id=row["id"],
        project_id=row["project_id"],
        user_id=row["user_id"],
        milestone_id=row["milestone_id"],
        title=row["title"],
        description=row["description"],
        kind=row["kind"],
        status=row["status"],
        depends_on=list(row["depends_on"] or []),
        agent_run_id=row["agent_run_id"],
        workflow_id=row["workflow_id"],
        requires_approval=row["requires_approval"],
        approved_at=row["approved_at"],
        attempt_count=row["attempt_count"],
        max_attempts=row["max_attempts"],
        last_error=row["last_error"],
        completion_note=row["completion_note"],
        completed_at=row["completed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _event(row: asyncpg.Record) -> EventRecord:
    return EventRecord(
        id=row["id"],
        project_id=row["project_id"],
        user_id=row["user_id"],
        kind=row["kind"],
        actor=row["actor"],
        task_id=row["task_id"],
        detail=row["detail"],
        created_at=row["created_at"],
    )


async def create(conn: asyncpg.Connection, user_id: UUID, payload: ProjectCreate) -> ProjectRecord:
    row = await conn.fetchrow(
        f"""
        insert into public.projects
            (user_id, title, goal, constraints, completion_criteria)
        values ($1, $2, $3, $4, $5)
        returning {_PROJECT_COLUMNS}
        """,
        user_id,
        payload.title,
        payload.goal,
        payload.constraints,
        payload.completion_criteria,
    )
    return _project(row)


async def get(conn: asyncpg.Connection, user_id: UUID, project_id: UUID) -> ProjectRecord | None:
    row = await conn.fetchrow(
        f"select {_PROJECT_COLUMNS} from public.projects where id = $1 and user_id = $2",
        project_id,
        user_id,
    )
    return _project(row) if row else None


async def list_page(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[ProjectRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_PROJECT_COLUMNS} from public.projects
         where user_id = $1
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_project(row) for row in rows[:limit]], len(rows) > limit


async def update(
    conn: asyncpg.Connection, user_id: UUID, project_id: UUID, payload: ProjectUpdate
) -> ProjectRecord | None:
    changes = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
        if value is not None
    }
    if not changes:
        return await get(conn, user_id, project_id)
    assignments: list[str] = []
    values: list[object] = [project_id, user_id]
    for column in ("title", "goal", "constraints", "completion_criteria"):
        if column in changes:
            values.append(changes[column])
            assignments.append(f"{column} = ${len(values)}")
    row = await conn.fetchrow(
        f"""
        update public.projects set {", ".join(assignments)}
         where id = $1 and user_id = $2 and status in ('active', 'paused')
        returning {_PROJECT_COLUMNS}
        """,
        *values,
    )
    return _project(row) if row else None


async def set_status(
    conn: asyncpg.Connection, user_id: UUID, project_id: UUID, status: str
) -> ProjectRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.projects
           set status = $3,
               finished_at = case when $3 in ('completed', 'cancelled') then now()
                                  else finished_at end,
               lease_token = null,
               lease_expires_at = null
         where id = $1 and user_id = $2
        returning {_PROJECT_COLUMNS}
        """,
        project_id,
        user_id,
        status,
    )
    return _project(row) if row else None


async def verify(
    conn: asyncpg.Connection, user_id: UUID, project_id: UUID, note: str
) -> ProjectRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.projects
           set status = 'completed', verified_at = now(), verification_note = $3,
               finished_at = now(), lease_token = null, lease_expires_at = null
         where id = $1 and user_id = $2 and status in ('active', 'paused')
        returning {_PROJECT_COLUMNS}
        """,
        project_id,
        user_id,
        note,
    )
    return _project(row) if row else None


async def add_milestone(
    conn: asyncpg.Connection, user_id: UUID, project_id: UUID, payload: ProjectMilestoneCreate
) -> MilestoneRecord | None:
    row = await conn.fetchrow(
        f"""
        insert into public.project_milestones
            (project_id, user_id, title, sequence, completion_criteria)
        select $1, $2, $3,
               coalesce((select max(sequence) from public.project_milestones
                          where project_id = $1), 0) + 1,
               $4
        where exists (select 1 from public.projects where id = $1 and user_id = $2)
        returning {_MILESTONE_COLUMNS}
        """,
        project_id,
        user_id,
        payload.title,
        payload.completion_criteria,
    )
    return _milestone(row) if row else None


async def milestones(
    conn: asyncpg.Connection, user_id: UUID, project_id: UUID
) -> list[MilestoneRecord]:
    rows = await conn.fetch(
        f"""
        select {_MILESTONE_COLUMNS} from public.project_milestones
         where project_id = $1 and user_id = $2 order by sequence
        """,
        project_id,
        user_id,
    )
    return [_milestone(row) for row in rows]


async def add_task(
    conn: asyncpg.Connection,
    user_id: UUID,
    project_id: UUID,
    payload: ProjectTaskCreate,
) -> TaskRecord | None:
    row = await conn.fetchrow(
        f"""
        insert into public.project_tasks
            (project_id, user_id, milestone_id, title, description, kind,
             depends_on, requires_approval, max_attempts)
        select $1, $2, $3, $4, $5, $6, $7, $8, $9
        where exists (select 1 from public.projects where id = $1 and user_id = $2)
        returning {_TASK_COLUMNS}
        """,
        project_id,
        user_id,
        payload.milestone_id,
        payload.title,
        payload.description,
        payload.kind,
        payload.depends_on,
        payload.requires_approval,
        payload.max_attempts,
    )
    return _task(row) if row else None


async def tasks(conn: asyncpg.Connection, user_id: UUID, project_id: UUID) -> list[TaskRecord]:
    rows = await conn.fetch(
        f"""
        select {_TASK_COLUMNS} from public.project_tasks
         where project_id = $1 and user_id = $2 order by created_at, id
        """,
        project_id,
        user_id,
    )
    return [_task(row) for row in rows]


async def get_task(conn: asyncpg.Connection, user_id: UUID, task_id: UUID) -> TaskRecord | None:
    row = await conn.fetchrow(
        f"select {_TASK_COLUMNS} from public.project_tasks where id = $1 and user_id = $2",
        task_id,
        user_id,
    )
    return _task(row) if row else None


async def set_task_status(
    conn: asyncpg.Connection,
    user_id: UUID,
    task_id: UUID,
    status: str,
    *,
    last_error: str | None = None,
    completion_note: str | None = None,
    agent_run_id: UUID | None = None,
    increment_attempt: bool = False,
) -> TaskRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.project_tasks
           set status = $3,
               last_error = $4,
               completion_note = coalesce($5, completion_note),
               agent_run_id = coalesce($6, agent_run_id),
               attempt_count = attempt_count + case when $7 then 1 else 0 end,
               completed_at = case when $3 = 'completed' then now() else completed_at end
         where id = $1 and user_id = $2
        returning {_TASK_COLUMNS}
        """,
        task_id,
        user_id,
        status,
        last_error,
        completion_note,
        agent_run_id,
        increment_attempt,
    )
    return _task(row) if row else None


async def approve_task(conn: asyncpg.Connection, user_id: UUID, task_id: UUID) -> TaskRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.project_tasks
           set status = 'ready', approved_at = now(), approval_note = null
         where id = $1 and user_id = $2 and status = 'waiting_approval'
        returning {_TASK_COLUMNS}
        """,
        task_id,
        user_id,
    )
    return _task(row) if row else None


async def add_event(
    conn: asyncpg.Connection,
    user_id: UUID,
    project_id: UUID,
    *,
    kind: str,
    actor: str,
    detail: str = "",
    task_id: UUID | None = None,
) -> EventRecord | None:
    row = await conn.fetchrow(
        f"""
        insert into public.project_events (project_id, user_id, kind, actor, task_id, detail)
        select $1, $2, $3, $4, $5, $6
        where exists (select 1 from public.projects where id = $1 and user_id = $2)
        returning {_EVENT_COLUMNS}
        """,
        project_id,
        user_id,
        kind,
        actor,
        task_id,
        detail[:2000],
    )
    return _event(row) if row else None


async def events(
    conn: asyncpg.Connection, user_id: UUID, project_id: UUID, *, limit: int = 50
) -> list[EventRecord]:
    rows = await conn.fetch(
        f"""
        select {_EVENT_COLUMNS} from public.project_events
         where project_id = $1 and user_id = $2
         order by created_at desc, id desc
         limit $3
        """,
        project_id,
        user_id,
        limit,
    )
    return [_event(row) for row in rows]


async def recover_expired(conn: asyncpg.Connection) -> int:
    result = await conn.execute(
        """
        update public.projects
           set lease_token = null, lease_expires_at = null
         where status = 'active' and lease_expires_at is not null
           and lease_expires_at < now()
        """
    )
    return int(result.split()[-1])


async def claim(
    conn: asyncpg.Connection, *, lease_seconds: int, exclude: list[UUID] | None = None
) -> ProjectRecord | None:
    row = await conn.fetchrow(
        f"""
        with candidate as (
            select id from public.projects
             where status = 'active'
               and (lease_expires_at is null or lease_expires_at < now())
               and id <> all($2::uuid[])
             order by created_at
             for update skip locked
             limit 1
        )
        update public.projects p
           set lease_token = gen_random_uuid(),
               lease_expires_at = now() + make_interval(secs => $1)
          from candidate
         where p.id = candidate.id
        returning {_PROJECT_COLUMNS_ALIASED}
        """,
        lease_seconds,
        exclude or [],
    )
    return _project(row) if row else None


async def release(
    conn: asyncpg.Connection,
    user_id: UUID,
    project_id: UUID,
    lease_token: UUID,
    *,
    checkpoint: dict[str, Any],
) -> bool:
    row = await conn.fetchval(
        """
        update public.projects
           set checkpoint = $4, lease_token = null, lease_expires_at = null
         where id = $1 and user_id = $2 and lease_token = $3
        returning id
        """,
        project_id,
        user_id,
        lease_token,
        checkpoint,
    )
    return row is not None
