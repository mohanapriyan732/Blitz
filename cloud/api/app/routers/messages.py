"""Conversation messages: persist user messages only (no LLM in M2)."""

from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Response

from app.contracts import MessageCreate, MessageResponse, Page
from app.deps import CurrentUser, DatabaseDep, PaginationDep
from app.errors import not_found
from app.rate_limit import enforce_rate_limit
from app.repositories import conversations, messages

router = APIRouter(
    prefix="/v1/conversations/{conversation_id}/messages",
    tags=["messages"],
    dependencies=[Depends(enforce_rate_limit)],
)


@router.post("", response_model=MessageResponse, status_code=201)
async def create_message(
    conversation_id: UUID,
    payload: MessageCreate,
    user: CurrentUser,
    db: DatabaseDep,
    response: Response,
) -> MessageResponse:
    """Persist a user message and update the conversation's activity time.

    With a ``client_message_id`` the operation is idempotent: a replay returns
    the existing message (200) instead of creating a duplicate (201).
    """
    try:
        async with db.transaction() as conn:
            if not await conversations.exists(conn, user.id, conversation_id):
                raise not_found("Conversation")
            message, created = await messages.create_user_message(
                conn,
                user_id=user.id,
                conversation_id=conversation_id,
                content=payload.content,
                client_message_id=payload.client_message_id,
            )
            if created:
                await conversations.touch_last_message(
                    conn, user.id, conversation_id, message.created_at
                )
    except asyncpg.ForeignKeyViolationError as exc:
        # Conversation was deleted between the ownership check and the insert.
        raise not_found("Conversation") from exc

    if not created:
        response.status_code = 200
    return message


@router.get("", response_model=Page[MessageResponse])
async def list_messages(
    conversation_id: UUID,
    user: CurrentUser,
    db: DatabaseDep,
    page: PaginationDep,
) -> Page[MessageResponse]:
    async with db.connection() as conn:
        if not await conversations.exists(conn, user.id, conversation_id):
            raise not_found("Conversation")
        items, has_more = await messages.list_page(
            conn, user.id, conversation_id, limit=page.limit, offset=page.offset
        )
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)
