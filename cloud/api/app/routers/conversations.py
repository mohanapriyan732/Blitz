"""Conversation management."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.contracts import ConversationCreate, ConversationResponse, Page
from app.deps import CurrentUser, DatabaseDep, PaginationDep
from app.errors import not_found
from app.rate_limit import enforce_rate_limit
from app.repositories import conversations

router = APIRouter(
    prefix="/v1/conversations",
    tags=["conversations"],
    dependencies=[Depends(enforce_rate_limit)],
)


@router.post("", response_model=ConversationResponse, status_code=201)
async def create_conversation(
    payload: ConversationCreate, user: CurrentUser, db: DatabaseDep
) -> ConversationResponse:
    async with db.connection() as conn:
        return await conversations.create(conn, user.id, payload)


@router.get("", response_model=Page[ConversationResponse])
async def list_conversations(
    user: CurrentUser,
    db: DatabaseDep,
    page: PaginationDep,
    include_archived: Annotated[bool, Query()] = False,
) -> Page[ConversationResponse]:
    async with db.connection() as conn:
        items, has_more = await conversations.list_page(
            conn,
            user.id,
            limit=page.limit,
            offset=page.offset,
            include_archived=include_archived,
        )
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/{conversation_id}", response_model=ConversationResponse)
async def get_conversation(
    conversation_id: UUID, user: CurrentUser, db: DatabaseDep
) -> ConversationResponse:
    async with db.connection() as conn:
        conversation = await conversations.get(conn, user.id, conversation_id)
    if conversation is None:
        raise not_found("Conversation")
    return conversation


@router.delete("/{conversation_id}", status_code=204, response_class=Response)
async def delete_conversation(
    conversation_id: UUID, user: CurrentUser, db: DatabaseDep
) -> Response:
    """Delete a conversation and cascade its messages."""
    async with db.connection() as conn:
        deleted = await conversations.delete(conn, user.id, conversation_id)
    if not deleted:
        raise not_found("Conversation")
    return Response(status_code=204)
