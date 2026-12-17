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


_SEARCH_COLUMNS = (
    "m.id, m.kind, m.content, m.importance, m.confidence, m.source, m.metadata, "
    "m.last_accessed_at, m.created_at, m.updated_at"
)


async def search(
    conn: asyncpg.Connection, user_id: UUID, *, query: str, limit: int
) -> list[MemoryResponse]:
    """Keyword-ranked active memories of one user (full-text, no embeddings).

    The message is tokenized by PostgreSQL, then reduced to distinct
    alphanumeric lexemes joined with OR, so a long sentence still matches a
    short memory. Non-alphanumeric lexemes are dropped (they could carry
    tsquery syntax) - a documented limitation for scripts without word
    boundaries.
    """
    rows = await conn.fetch(
        f"""
        with tokens as (
            select distinct lexeme
              from unnest(tsvector_to_array(to_tsvector('simple', $3))) as lexeme
             where lexeme ~ '^[[:alnum:]_]+$'
               and char_length(lexeme) >= 3
             limit 12
        ),
        q as (
            select to_tsquery(
                'simple',
                coalesce((select string_agg(lexeme, ' | ') from tokens), 'blitznomatch')
            ) as query
        )
        select {_SEARCH_COLUMNS}
          from public.memories m, q
         where m.user_id = $1
           and m.deleted_at is null
           and m.content_tsv @@ q.query
         order by ts_rank(m.content_tsv, q.query) desc,
                  m.importance desc,
                  m.created_at desc
         limit $2
        """,
        user_id,
        limit,
        query[:512],
    )
    return [_to_memory(row) for row in rows]


async def content_exists(conn: asyncpg.Connection, user_id: UUID, content: str) -> bool:
    return bool(
        await conn.fetchval(
            """
            select 1
              from public.memories
             where user_id = $1
               and deleted_at is null
               and lower(content) = lower($2)
             limit 1
            """,
            user_id,
            content,
        )
    )


async def create_from_conversation(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    kind: str,
    content: str,
    importance: int,
    source_message_id: UUID,
) -> MemoryResponse:
    row = await conn.fetchrow(
        f"""
        insert into public.memories
            (user_id, kind, content, importance, source, source_message_id)
        values ($1, $2, $3, $4, 'conversation', $5)
        returning {_COLUMNS}
        """,
        user_id,
        kind,
        content,
        importance,
        source_message_id,
    )
    return _to_memory(row)
