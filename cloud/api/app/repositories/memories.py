"""Memory repository. Deletion is always a soft delete."""

from uuid import UUID

import asyncpg

from app.contracts import MemoryCreate, MemoryResponse

_COLUMNS = (
    "id, kind, content, importance, confidence, source, metadata, "
    "last_accessed_at, created_at, updated_at"
)


def _to_memory(row: asyncpg.Record) -> MemoryResponse:
    return MemoryResponse(
        id=row["id"],
        kind=row["kind"],
        content=row["content"],
        importance=row["importance"],
        confidence=row["confidence"],
        source=row["source"],
        metadata=row["metadata"],
        last_accessed_at=row["last_accessed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(conn: asyncpg.Connection, user_id: UUID, payload: MemoryCreate) -> MemoryResponse:
    # source is server-controlled: API-created memories are always 'manual'.
    row = await conn.fetchrow(
        f"""
        insert into public.memories (user_id, kind, content, importance, source)
        values ($1, $2, $3, $4, 'manual')
        returning {_COLUMNS}
        """,
        user_id,
        payload.kind,
        payload.content,
        payload.importance,
    )
    return _to_memory(row)


async def list_page(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    limit: int,
    offset: int,
    kind: str | None = None,
) -> tuple[list[MemoryResponse], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.memories
         where user_id = $1
           and deleted_at is null
           and ($4::text is null or kind = $4)
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
        kind,
    )
    return [_to_memory(row) for row in rows[:limit]], len(rows) > limit


async def soft_delete(conn: asyncpg.Connection, user_id: UUID, memory_id: UUID) -> bool:
    row = await conn.fetchval(
        """
        update public.memories
           set deleted_at = now()
         where id = $1 and user_id = $2 and deleted_at is null
        returning id
        """,
        memory_id,
        user_id,
    )
    return row is not None
