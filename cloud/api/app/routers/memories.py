"""Memory management: create, list (paginated/filterable), soft delete."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.contracts import MemoryCreate, MemoryResponse, Page
from app.deps import CurrentUser, DatabaseDep, MemoryServiceDep, PaginationDep
from app.errors import ApiError, ErrorCode, not_found
from app.rate_limit import enforce_rate_limit
from app.repositories import memories
from app.services.memory import MemoryRejected

router = APIRouter(
    prefix="/v1/memories", tags=["memories"], dependencies=[Depends(enforce_rate_limit)]
)

MemoryKind = Literal["preference", "fact", "episodic", "instruction"]


@router.post("", response_model=MemoryResponse, status_code=201)
async def create_memory(
    payload: MemoryCreate, user: CurrentUser, db: DatabaseDep, service: MemoryServiceDep
) -> MemoryResponse:
    """Create a memory through the policy service (secrets are rejected)."""
    async with db.connection() as conn:
        try:
            return await service.create_manual(conn, user.id, payload)
        except MemoryRejected as exc:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, str(exc)) from exc


@router.get("", response_model=Page[MemoryResponse])
async def list_memories(
    user: CurrentUser,
    db: DatabaseDep,
    page: PaginationDep,
    kind: Annotated[MemoryKind | None, Query()] = None,
) -> Page[MemoryResponse]:
    """Active memories only, newest first, optionally filtered by kind."""
    async with db.connection() as conn:
        items, has_more = await memories.list_page(
            conn, user.id, limit=page.limit, offset=page.offset, kind=kind
        )
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.delete("/{memory_id}", status_code=204, response_class=Response)
async def delete_memory(memory_id: UUID, user: CurrentUser, db: DatabaseDep) -> Response:
    """Soft delete: hidden immediately, purged after the retention window."""
    async with db.connection() as conn:
        deleted = await memories.soft_delete(conn, user.id, memory_id)
    if not deleted:
        raise not_found("Memory")
    return Response(status_code=204)
