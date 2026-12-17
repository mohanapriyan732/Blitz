"""Message repository.

Messages are immutable. User-message creation is idempotent when the client
supplies ``client_message_id``; assistant replies are idempotent per
``reply_to_message_id`` (partial unique index).
"""

from uuid import UUID

import asyncpg

from app.contracts import MessageResponse

_COLUMNS = (
    "id, conversation_id, role, content, client_message_id, "
    "provider, model, token_count, reply_to_message_id, created_at"
)


def _to_message(row: asyncpg.Record) -> MessageResponse:
    return MessageResponse(
        id=row["id"],
        conversation_id=row["conversation_id"],
        role=row["role"],
        content=row["content"],
        client_message_id=row["client_message_id"],
        provider=row["provider"],
        model=row["model"],
        token_count=row["token_count"],
        reply_to_message_id=row["reply_to_message_id"],
        created_at=row["created_at"],
    )


async def create_user_message(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    conversation_id: UUID,
    content: str,
    client_message_id: str | None,
) -> tuple[MessageResponse, bool]:
    """Insert a user message; on client-id replay return the existing row.

    Returns ``(message, created)``. The caller must have verified that the
    conversation belongs to ``user_id``.
    """
    row = await conn.fetchrow(
        f"""
        insert into public.messages
            (conversation_id, user_id, role, content, client_message_id)
        values ($1, $2, 'user', $3, $4)
        on conflict (conversation_id, client_message_id)
            where client_message_id is not null
        do nothing
        returning {_COLUMNS}
        """,
        conversation_id,
        user_id,
        content,
        client_message_id,
    )
    if row is not None:
        return _to_message(row), True

    replay = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.messages
         where conversation_id = $1
           and user_id = $2
           and client_message_id = $3
        """,
        conversation_id,
        user_id,
        client_message_id,
    )
    if replay is None:  # pragma: no cover - invariant: conflict implies row exists
        raise RuntimeError("message replay could not be resolved")
    return _to_message(replay), False


async def create_assistant_message(
    conn: asyncpg.Connection,
    *,
    user_id: UUID,
    conversation_id: UUID,
    content: str,
    reply_to_message_id: UUID,
    provider: str,
    model: str,
    token_count: int | None,
) -> tuple[MessageResponse, bool]:
    """Persist an assistant reply exactly once per user message."""
    row = await conn.fetchrow(
        f"""
        insert into public.messages
            (conversation_id, user_id, role, content, reply_to_message_id,
             provider, model, token_count)
        values ($1, $2, 'assistant', $3, $4, $5, $6, $7)
        on conflict (conversation_id, reply_to_message_id)
            where reply_to_message_id is not null
        do nothing
        returning {_COLUMNS}
        """,
        conversation_id,
        user_id,
        content,
        reply_to_message_id,
        provider,
        model,
        token_count,
    )
    if row is not None:
        return _to_message(row), True

    existing = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.messages
         where conversation_id = $1
           and user_id = $2
           and reply_to_message_id = $3
           and role = 'assistant'
        """,
        conversation_id,
        user_id,
        reply_to_message_id,
    )
    if existing is None:  # pragma: no cover - invariant: conflict implies row exists
        raise RuntimeError("assistant reply replay could not be resolved")
    return _to_message(existing), False


async def get_reply_for(
    conn: asyncpg.Connection,
    user_id: UUID,
    conversation_id: UUID,
    user_message_id: UUID,
) -> MessageResponse | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.messages
         where conversation_id = $1
           and user_id = $2
           and reply_to_message_id = $3
           and role = 'assistant'
         limit 1
        """,
        conversation_id,
        user_id,
        user_message_id,
    )
    return _to_message(row) if row else None


async def list_before(
    conn: asyncpg.Connection,
    user_id: UUID,
    conversation_id: UUID,
    *,
    before_id: UUID,
    limit: int,
) -> list[MessageResponse]:
    """Recent conversational messages older than ``before_id``, newest first."""
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.messages
         where conversation_id = $1
           and user_id = $2
           and role in ('user', 'assistant')
           and (created_at, id) < (
               select created_at, id
                 from public.messages
                where id = $3 and user_id = $2
           )
         order by created_at desc, id desc
         limit $4
        """,
        conversation_id,
        user_id,
        before_id,
        limit,
    )
    return [_to_message(row) for row in rows]


async def list_page(
    conn: asyncpg.Connection,
    user_id: UUID,
    conversation_id: UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[MessageResponse], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.messages
         where conversation_id = $1 and user_id = $2
         order by created_at desc, id desc
         limit $3 offset $4
        """,
        conversation_id,
        user_id,
        limit + 1,
        offset,
    )
    return [_to_message(row) for row in rows[:limit]], len(rows) > limit


async def count_for_conversation(
    conn: asyncpg.Connection, user_id: UUID, conversation_id: UUID
) -> int:
    return await conn.fetchval(
        """
        select count(*)
          from public.messages
         where conversation_id = $1 and user_id = $2
        """,
        conversation_id,
        user_id,
    )
