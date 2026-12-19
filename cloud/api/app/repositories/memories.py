"""Memory repository.

All reads and writes are user-scoped: the owner id always comes from the
verified JWT, never from a request body. Deletion is a soft delete by default;
a permanent delete is explicit. Archived rows are retained but never retrieved.
"""

from uuid import UUID

import asyncpg

from app.contracts import (
    MemoryCreate,
    MemoryPreferencesResponse,
    MemoryResponse,
    MemoryUpdate,
)

_COLUMNS = (
    "id, kind, content, importance, confidence, source, origin, metadata, "
    "last_accessed_at, archived_at, expires_at, review_at, created_at, updated_at"
)


def _to_memory(row: asyncpg.Record) -> MemoryResponse:
    return MemoryResponse(
        id=row["id"],
        kind=row["kind"],
        content=row["content"],
        importance=row["importance"],
        confidence=float(row["confidence"]) if row["confidence"] is not None else None,
        source=row["source"],
        origin=row["origin"],
        metadata=row["metadata"],
        last_accessed_at=row["last_accessed_at"],
        archived_at=row["archived_at"],
        expires_at=row["expires_at"],
        review_at=row["review_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def get(conn: asyncpg.Connection, user_id: UUID, memory_id: UUID) -> MemoryResponse | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS} from public.memories
         where id = $1 and user_id = $2 and deleted_at is null
        """,
        memory_id,
        user_id,
    )
    return _to_memory(row) if row else None


async def create(
    conn: asyncpg.Connection,
    user_id: UUID,
    payload: MemoryCreate,
    *,
    origin: str = "explicit",
    confidence: float | None = None,
) -> MemoryResponse:
    # source is server-controlled: API-created memories are always 'manual'.
    row = await conn.fetchrow(
        f"""
        insert into public.memories
            (user_id, kind, content, importance, source, origin, confidence)
        values ($1, $2, $3, $4, 'manual', $5, $6)
        returning {_COLUMNS}
        """,
        user_id,
        payload.kind,
        payload.content,
        payload.importance,
        origin,
        confidence,
    )
    return _to_memory(row)


async def list_page(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    limit: int,
    offset: int,
    kind: str | None = None,
    query: str | None = None,
    archived: bool = False,
) -> tuple[list[MemoryResponse], bool]:
    """Active (or archived) memories of one user, optionally filtered/searched."""
    rows = await conn.fetch(
        f"""
        with tokens as (
            select distinct lexeme
              from unnest(tsvector_to_array(to_tsvector('simple', $5))) as lexeme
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
        select {_COLUMNS}
          from public.memories, q
         where user_id = $1
           and deleted_at is null
           and (($6 and archived_at is not null) or (not $6 and archived_at is null))
           and ($4::text is null or kind = $4)
           and ($5::text is null or content_tsv @@ q.query)
         order by
           case when $5::text is null then 0 else ts_rank(content_tsv, q.query) end desc,
           importance desc,
           coalesce(confidence, 1) desc,
           created_at desc,
           id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
        kind,
        query[:512] if query else None,
        archived,
    )
    return [_to_memory(row) for row in rows[:limit]], len(rows) > limit


async def update(
    conn: asyncpg.Connection, user_id: UUID, memory_id: UUID, payload: MemoryUpdate
) -> MemoryResponse | None:
    """User correction: always wins over inferred data."""
    changes = payload.model_dump(exclude_unset=True)
    assignments = ["origin = 'user_corrected'", "confidence = 1.0", "updated_at = now()"]
    values: list[object] = [memory_id, user_id]
    if "content" in changes:
        # Keep what was corrected so stale inference can be rejected later.
        assignments.append("metadata = metadata || jsonb_build_object('corrected_from', content)")
    for column in ("kind", "content", "importance", "expires_at", "review_at"):
        if column in changes:
            values.append(changes[column])
            assignments.append(f"{column} = ${len(values)}")
    row = await conn.fetchrow(
        f"""
        update public.memories
           set {", ".join(assignments)}
         where id = $1 and user_id = $2 and deleted_at is null
        returning {_COLUMNS}
        """,
        *values,
    )
    return _to_memory(row) if row else None


async def archive(
    conn: asyncpg.Connection, user_id: UUID, memory_id: UUID
) -> MemoryResponse | None:
    row = await conn.fetchrow(
        f"""
        update public.memories
           set archived_at = now()
         where id = $1 and user_id = $2 and deleted_at is null and archived_at is null
        returning {_COLUMNS}
        """,
        memory_id,
        user_id,
    )
    return _to_memory(row) if row else None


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


async def soft_delete_all(conn: asyncpg.Connection, user_id: UUID) -> int:
    rows = await conn.fetch(
        """
        update public.memories
           set deleted_at = now()
         where user_id = $1 and deleted_at is null
         returning id
        """,
        user_id,
    )
    return len(rows)


async def hard_delete(conn: asyncpg.Connection, user_id: UUID, memory_id: UUID) -> bool:
    """Permanent removal, allowed even for an already soft-deleted row."""
    row = await conn.fetchval(
        "delete from public.memories where id = $1 and user_id = $2 returning id",
        memory_id,
        user_id,
    )
    return row is not None


_SEARCH_COLUMNS = (
    "m.id, m.kind, m.content, m.importance, m.confidence, m.source, m.origin, "
    "m.metadata, m.last_accessed_at, m.archived_at, m.expires_at, m.review_at, "
    "m.created_at, m.updated_at"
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
           and m.archived_at is null
           and m.content_tsv @@ q.query
         order by ts_rank(m.content_tsv, q.query) desc,
                  (case when m.kind in ('instruction', 'preference') then 1 else 0 end) desc,
                  m.importance desc,
                  coalesce(m.confidence, 1) desc,
                  m.created_at desc
         limit $2
        """,
        user_id,
        limit,
        query[:512],
    )
    return [_to_memory(row) for row in rows]


async def touch_accessed(conn: asyncpg.Connection, user_id: UUID, memory_ids: list[UUID]) -> None:
    if not memory_ids:
        return
    await conn.execute(
        """
        update public.memories
           set last_accessed_at = now()
         where user_id = $1 and id = any($2::uuid[]) and deleted_at is null
        """,
        user_id,
        memory_ids,
    )


async def content_exists(conn: asyncpg.Connection, user_id: UUID, content: str) -> bool:
    return bool(
        await conn.fetchval(
            """
            select 1
              from public.memories
             where user_id = $1
               and deleted_at is null
               and archived_at is null
               and lower(content) = lower($2)
             limit 1
            """,
            user_id,
            content,
        )
    )


async def recent_active(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int = 50
) -> list[asyncpg.Record]:
    """Recent active rows (content, kind, origin) for duplicate/conflict checks."""
    return await conn.fetch(
        """
        select content, kind, origin, metadata
          from public.memories
         where user_id = $1 and deleted_at is null and archived_at is null
         order by created_at desc
         limit $2
        """,
        user_id,
        limit,
    )


async def create_from_conversation(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    kind: str,
    content: str,
    importance: int,
    source_message_id: UUID,
    confidence: float | None = None,
) -> MemoryResponse:
    row = await conn.fetchrow(
        f"""
        insert into public.memories
            (user_id, kind, content, importance, source, source_message_id,
             origin, confidence)
        values ($1, $2, $3, $4, 'conversation', $5, 'inferred', $6)
        returning {_COLUMNS}
        """,
        user_id,
        kind,
        content,
        importance,
        source_message_id,
        confidence,
    )
    return _to_memory(row)


async def auto_extraction_enabled(conn: asyncpg.Connection, user_id: UUID) -> bool:
    value = await conn.fetchval(
        "select auto_extraction from public.memory_preferences where user_id = $1",
        user_id,
    )
    return True if value is None else bool(value)


async def get_preferences(conn: asyncpg.Connection, user_id: UUID) -> MemoryPreferencesResponse:
    row = await conn.fetchrow(
        """
        insert into public.memory_preferences (user_id)
        values ($1)
        on conflict (user_id) do nothing
        returning auto_extraction, updated_at
        """,
        user_id,
    )
    if row is None:
        row = await conn.fetchrow(
            "select auto_extraction, updated_at from public.memory_preferences where user_id = $1",
            user_id,
        )
    return MemoryPreferencesResponse(
        auto_extraction=row["auto_extraction"], updated_at=row["updated_at"]
    )


async def update_preferences(
    conn: asyncpg.Connection, user_id: UUID, *, auto_extraction: bool
) -> MemoryPreferencesResponse:
    row = await conn.fetchrow(
        """
        insert into public.memory_preferences (user_id, auto_extraction)
        values ($1, $2)
        on conflict (user_id) do update set auto_extraction = excluded.auto_extraction
        returning auto_extraction, updated_at
        """,
        user_id,
        auto_extraction,
    )
    return MemoryPreferencesResponse(
        auto_extraction=row["auto_extraction"], updated_at=row["updated_at"]
    )
