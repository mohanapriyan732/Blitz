"""Human approval decisions (owner only)."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.contracts import ApprovalResponse, Page
from app.deps import ApprovalServiceDep, CurrentUser, PaginationDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/approvals",
    tags=["approvals"],
    dependencies=[Depends(enforce_rate_limit)],
)


@router.get("", response_model=Page[ApprovalResponse])
async def list_approvals(
    user: CurrentUser, service: ApprovalServiceDep, page: PaginationDep
) -> Page[ApprovalResponse]:
    items, has_more = await service.list_pending(user.id, limit=page.limit, offset=page.offset)
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/{approval_id}", response_model=ApprovalResponse)
async def get_approval(
    approval_id: UUID, user: CurrentUser, service: ApprovalServiceDep
) -> ApprovalResponse:
    return await service.get(user.id, approval_id)


@router.post("/{approval_id}/approve", response_model=ApprovalResponse)
async def approve(
    approval_id: UUID, user: CurrentUser, service: ApprovalServiceDep
) -> ApprovalResponse:
    return await service.decide(user.id, approval_id, approve=True)


@router.post("/{approval_id}/reject", response_model=ApprovalResponse)
async def reject(
    approval_id: UUID, user: CurrentUser, service: ApprovalServiceDep
) -> ApprovalResponse:
    return await service.decide(user.id, approval_id, approve=False)
