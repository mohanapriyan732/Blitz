"""Conversation repository."""

from datetime import datetime
from uuid import UUID

import asyncpg

from app.contracts import ConversationCreate, ConversationResponse

_COLUMNS = "id, title, last_message_at, archived_at, created_at, updated_at"


def _to_conversation(row: asyncpg.Record) -> ConversationResponse:
    return ConversationResponse(
        id=row["id"],
        title=row["title"],
        last_message_at=row["last_message_at"],
        archived_at=row["archived_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def create(
    conn: asyncpg.Connection, user_id: UUID, payload: ConversationCreate
) -> ConversationResponse:
    row = await conn.fetchrow(
        f"""
        insert into public.conversations (user_id, title)
        values ($1, $2)
        returning {_COLUMNS}
        """,
        user_id,
        payload.title,
    )
    return _to_conversation(row)


async def list_page(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    limit: int,
    offset: int,
    include_archived: bool = False,
) -> tuple[list[ConversationResponse], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.conversations
         where user_id = $1
           and ($4::boolean or archived_at is null)
         order by last_message_at desc nulls last, created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
        include_archived,
    )
    return [_to_conversation(row) for row in rows[:limit]], len(rows) > limit


async def get(
    conn: asyncpg.Connection, user_id: UUID, conversation_id: UUID
) -> ConversationResponse | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS}
          from public.conversations
         where id = $1 and user_id = $2
        """,
        conversation_id,
        user_id,
    )
    return _to_conversation(row) if row else None


async def exists(conn: asyncpg.Connection, user_id: UUID, conversation_id: UUID) -> bool:
    return bool(
        await conn.fetchval(
            "select 1 from public.conversations where id = $1 and user_id = $2",
            conversation_id,
            user_id,
        )
    )


async def delete(conn: asyncpg.Connection, user_id: UUID, conversation_id: UUID) -> bool:
    row = await conn.fetchval(
        """
        delete from public.conversations
         where id = $1 and user_id = $2
        returning id
        """,
        conversation_id,
        user_id,
    )
    return row is not None


async def touch_last_message(
    conn: asyncpg.Connection,
    user_id: UUID,
    conversation_id: UUID,
    at: datetime,
) -> None:
    await conn.execute(
        """
        update public.conversations
           set last_message_at = greatest(coalesce(last_message_at, $3), $3)
         where id = $1 and user_id = $2
        """,
        conversation_id,
        user_id,
        at,
    )
