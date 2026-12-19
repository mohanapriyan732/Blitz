"""Memory management centre API.

Ownership always comes from the verified JWT (``CurrentUser``); no user id is
ever read from a request body. Cross-user ids return 404, never 403, so their
existence is not disclosed.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.contracts import (
    MemoryClearResponse,
    MemoryCreate,
    MemoryPreferencesResponse,
    MemoryPreferencesUpdate,
    MemoryResponse,
    MemoryUpdate,
    Page,
)
from app.deps import CurrentUser, DatabaseDep, MemoryServiceDep, PaginationDep
from app.errors import ApiError, ErrorCode, not_found
from app.rate_limit import enforce_rate_limit
from app.services.memory import MemoryRejected

router = APIRouter(
    prefix="/v1/memories", tags=["memories"], dependencies=[Depends(enforce_rate_limit)]
)

MemoryKind = Literal["preference", "fact", "episodic", "instruction", "goal", "project"]


@router.post("", response_model=MemoryResponse, status_code=201)
async def create_memory(
    payload: MemoryCreate, user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> MemoryResponse:
    """Create an explicit memory (secrets are rejected)."""
    async with db.connection() as conn:
        try:
            return await service.create_manual(conn, user.id, payload)
        except MemoryRejected as exc:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, str(exc)) from exc


@router.get("", response_model=Page[MemoryResponse])
async def list_memories(
    user: CurrentUser,
    db: DatabaseDep,
    service: MemoryServiceDep,
    page: PaginationDep,
    kind: Annotated[MemoryKind | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=512)] = None,
    archived: bool = False,
) -> Page[MemoryResponse]:
    """Active memories (or archived ones), newest/ranked first, optional search."""
    async with db.connection() as conn:
        items, has_more = await service.list(
            conn,
            user.id,
            limit=page.limit,
            offset=page.offset,
            kind=kind,
            query=q,
            archived=archived,
        )
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/preferences", response_model=MemoryPreferencesResponse)
async def get_memory_preferences(
    user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> MemoryPreferencesResponse:
    async with db.connection() as conn:
        return await service.preferences(conn, user.id)


@router.patch("/preferences", response_model=MemoryPreferencesResponse)
async def update_memory_preferences(
    payload: MemoryPreferencesUpdate,
    user: CurrentUser,
    db: DatabaseDep,
    service: MemoryServiceDep,
) -> MemoryPreferencesResponse:
    async with db.connection() as conn:
        return await service.update_preferences(
            conn, user.id, auto_extraction=payload.auto_extraction
        )


@router.delete("", response_model=MemoryClearResponse)
async def clear_memories(
    user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> MemoryClearResponse:
    """Soft-delete every memory of the caller; excluded from retrieval at once."""
    async with db.connection() as conn:
        deleted = await service.clear_all(conn, user.id)
    return MemoryClearResponse(deleted=deleted)


@router.get("/{memory_id}", response_model=MemoryResponse)
async def get_memory(
    memory_id: UUID, user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> MemoryResponse:
    async with db.connection() as conn:
        memory = await service.get(conn, user.id, memory_id)
    if memory is None:
        raise not_found("Memory")
    return memory


@router.patch("/{memory_id}", response_model=MemoryResponse)
async def update_memory(
    memory_id: UUID,
    payload: MemoryUpdate,
    user: CurrentUser,
    db: DatabaseDep,
    service: MemoryServiceDep,
) -> MemoryResponse:
    """User correction. Marks the memory user_corrected (it wins over inference)."""
    async with db.connection() as conn:
        try:
            updated = await service.update(conn, user.id, memory_id, payload)
        except MemoryRejected as exc:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, str(exc)) from exc
    if updated is None:
        raise not_found("Memory")
    return updated


@router.post("/{memory_id}/archive", response_model=MemoryResponse)
async def archive_memory(
    memory_id: UUID, user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> MemoryResponse:
    async with db.connection() as conn:
        archived = await service.archive(conn, user.id, memory_id)
    if archived is None:
        raise not_found("Memory")
    return archived


@router.delete("/{memory_id}", status_code=204, response_class=Response)
async def delete_memory(
    memory_id: UUID, user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> Response:
    """Soft delete: hidden from retrieval immediately, purged after retention."""
    async with db.connection() as conn:
        deleted = await service.delete(conn, user.id, memory_id)
    if not deleted:
        raise not_found("Memory")
    return Response(status_code=204)


@router.delete("/{memory_id}/permanent", status_code=204, response_class=Response)
async def permanently_delete_memory(
    memory_id: UUID, user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> Response:
    async with db.connection() as conn:
        deleted = await service.delete_permanent(conn, user.id, memory_id)
    if not deleted:
        raise not_found("Memory")
    return Response(status_code=204)
