"""Proactive suggestions and preferences (all user-scoped).

Suggestions are derived data with an auditable reason. This repository never
executes an action; it only stores, lists and dismisses suggestions.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg

from app.contracts import (
    ProactivePreferencesResponse,
    ProactivePreferencesUpdate,
)

_PREF_COLUMNS = (
    "enabled, calendar_suggestions, approval_suggestions, workflow_suggestions, "
    "goal_suggestions, quiet_hours_start, quiet_hours_end, max_per_day, updated_at"
)
_SUGGESTION_COLUMNS = (
    "id, user_id, category, title, body, reason, status, workflow_id, "
    "approval_id, memory_id, expires_at, notified_at, created_at"
)


@dataclass(frozen=True)
class SuggestionRecord:
    id: UUID
    user_id: UUID
    category: str
    title: str
    body: str
    reason: str
    status: str
    workflow_id: UUID | None
    approval_id: UUID | None
    memory_id: UUID | None
    expires_at: datetime | None
    notified_at: datetime | None
    created_at: datetime


def _preferences(row: asyncpg.Record) -> ProactivePreferencesResponse:
    return ProactivePreferencesResponse(
        enabled=row["enabled"],
        calendar_suggestions=row["calendar_suggestions"],
        approval_suggestions=row["approval_suggestions"],
        workflow_suggestions=row["workflow_suggestions"],
        goal_suggestions=row["goal_suggestions"],
        quiet_hours_start=row["quiet_hours_start"],
        quiet_hours_end=row["quiet_hours_end"],
        max_per_day=row["max_per_day"],
        updated_at=row["updated_at"],
    )


def _suggestion(row: asyncpg.Record) -> SuggestionRecord:
    return SuggestionRecord(
        id=row["id"],
        user_id=row["user_id"],
        category=row["category"],
        title=row["title"],
        body=row["body"],
        reason=row["reason"],
        status=row["status"],
        workflow_id=row["workflow_id"],
        approval_id=row["approval_id"],
        memory_id=row["memory_id"],
        expires_at=row["expires_at"],
        notified_at=row["notified_at"],
        created_at=row["created_at"],
    )


async def get_preferences(conn: asyncpg.Connection, user_id: UUID) -> ProactivePreferencesResponse:
    row = await conn.fetchrow(
        f"""
        insert into public.proactive_preferences (user_id) values ($1)
        on conflict (user_id) do nothing
        returning {_PREF_COLUMNS}
        """,
        user_id,
    )
    if row is None:
        row = await conn.fetchrow(
            f"select {_PREF_COLUMNS} from public.proactive_preferences where user_id = $1",
            user_id,
        )
    return _preferences(row)


async def update_preferences(
    conn: asyncpg.Connection, user_id: UUID, payload: ProactivePreferencesUpdate
) -> ProactivePreferencesResponse:
    await conn.execute(
        "insert into public.proactive_preferences (user_id) values ($1) "
        "on conflict (user_id) do nothing",
        user_id,
    )
    changes = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
        if value is not None
    }
    if not changes:
        return await get_preferences(conn, user_id)
    assignments: list[str] = []
    values: list[object] = [user_id]
    for column in (
        "enabled",
        "calendar_suggestions",
        "approval_suggestions",
        "workflow_suggestions",
        "goal_suggestions",
        "quiet_hours_start",
        "quiet_hours_end",
        "max_per_day",
    ):
        if column in changes:
            values.append(changes[column])
            assignments.append(f"{column} = ${len(values)}")
    row = await conn.fetchrow(
        f"""
        update public.proactive_preferences set {", ".join(assignments)}
         where user_id = $1
        returning {_PREF_COLUMNS}
        """,
        *values,
    )
    return _preferences(row)


async def list_due_users(conn: asyncpg.Connection, *, limit: int, stale_minutes: int) -> list[UUID]:
    rows = await conn.fetch(
        """
        select p.id
          from public.profiles p
          left join public.proactive_preferences pref on pref.user_id = p.id
         where coalesce(pref.enabled, true)
           and (
             pref.last_run_at is null
             or pref.last_run_at < now() - make_interval(mins => $2)
           )
         order by coalesce(pref.last_run_at, 'epoch'::timestamptz) asc
         limit $1
        """,
        limit,
        stale_minutes,
    )
    return [row["id"] for row in rows]


async def mark_run(conn: asyncpg.Connection, user_id: UUID) -> None:
    await conn.execute(
        """
        insert into public.proactive_preferences (user_id, last_run_at)
        values ($1, now())
        on conflict (user_id) do update set last_run_at = now()
        """,
        user_id,
    )


async def insert_suggestion(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    category: str,
    title: str,
    body: str,
    reason: str,
    dedupe_key: str,
    workflow_id: UUID | None = None,
    approval_id: UUID | None = None,
    memory_id: UUID | None = None,
    expires_at: datetime | None = None,
) -> SuggestionRecord | None:
    """Unique (user, dedupe_key): repeated generations never duplicate."""
    row = await conn.fetchrow(
        f"""
        insert into public.proactive_suggestions
            (user_id, category, title, body, reason, dedupe_key, workflow_id,
             approval_id, memory_id, expires_at)
        values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
        on conflict (user_id, dedupe_key) do nothing
        returning {_SUGGESTION_COLUMNS}
        """,
        user_id,
        category,
        title[:200],
        body[:1000],
        reason[:500],
        dedupe_key[:200],
        workflow_id,
        approval_id,
        memory_id,
        expires_at,
    )
    return _suggestion(row) if row else None


async def mark_notified(conn: asyncpg.Connection, suggestion_id: UUID) -> None:
    await conn.execute(
        "update public.proactive_suggestions set notified_at = now() where id = $1",
        suggestion_id,
    )


async def list_suggestions(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    status: str,
    limit: int,
    offset: int,
) -> tuple[list[SuggestionRecord], bool]:
    rows = await conn.fetch(
        f"""
        select {_SUGGESTION_COLUMNS} from public.proactive_suggestions
         where user_id = $1 and status = $4
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
        status,
    )
    return [_suggestion(row) for row in rows[:limit]], len(rows) > limit


async def dismiss(
    conn: asyncpg.Connection, user_id: UUID, suggestion_id: UUID
) -> SuggestionRecord | None:
    row = await conn.fetchrow(
        f"""
        update public.proactive_suggestions set status = 'dismissed'
         where id = $1 and user_id = $2 and status = 'pending'
        returning {_SUGGESTION_COLUMNS}
        """,
        suggestion_id,
        user_id,
    )
    return _suggestion(row) if row else None


async def count_notified_since(conn: asyncpg.Connection, user_id: UUID, since: datetime) -> int:
    return await conn.fetchval(
        """
        select count(*) from public.proactive_suggestions
         where user_id = $1 and notified_at is not null and notified_at >= $2
        """,
        user_id,
        since,
    )


async def expire_stale(conn: asyncpg.Connection, user_id: UUID) -> int:
    result = await conn.execute(
        """
        update public.proactive_suggestions set status = 'expired'
         where user_id = $1 and status = 'pending' and expires_at is not null
           and expires_at < now()
        """,
        user_id,
    )
    return int(result.split()[-1])


# ---------------------------------------------------------------------------
# Grounded source queries (owner-scoped)
# ---------------------------------------------------------------------------


async def expiring_approvals(
    conn: asyncpg.Connection, user_id: UUID, *, within_hours: int, limit: int
):
    return await conn.fetch(
        """
        select id, action_summary, expires_at
          from public.approval_requests
         where user_id = $1 and status = 'pending' and expires_at > now()
           and expires_at <= now() + make_interval(hours => $2)
         order by expires_at asc
         limit $3
        """,
        user_id,
        within_hours,
        limit,
    )


async def workflows_attention(conn: asyncpg.Connection, user_id: UUID, *, limit: int):
    return await conn.fetch(
        """
        select id, title, status, updated_at
          from public.workflows
         where user_id = $1 and status in ('failed', 'paused')
         order by updated_at desc
         limit $2
        """,
        user_id,
        limit,
    )


async def stale_goal_memories(
    conn: asyncpg.Connection, user_id: UUID, *, older_than_days: int, limit: int
):
    return await conn.fetch(
        """
        select id, kind, content, updated_at
          from public.memories
         where user_id = $1 and deleted_at is null and archived_at is null
           and kind in ('goal', 'project')
           and updated_at < now() - make_interval(days => $2)
         order by updated_at asc
         limit $3
        """,
        user_id,
        older_than_days,
        limit,
    )


async def upcoming_automations(
    conn: asyncpg.Connection, user_id: UUID, *, within_hours: int, limit: int
):
    return await conn.fetch(
        """
        select id, title, next_run_at
          from public.automations
         where user_id = $1 and status = 'active' and next_run_at is not null
           and next_run_at <= now() + make_interval(hours => $2)
         order by next_run_at asc
         limit $3
        """,
        user_id,
        within_hours,
        limit,
    )
