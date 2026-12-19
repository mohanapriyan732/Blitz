"""Planning previews: propose, clarify, persist, then execute on confirmation."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.contracts import (
    Page,
    PlanClarifyRequest,
    PlanDraftResponse,
    PlanExecutionResponse,
    WorkflowPlanRequest,
)
from app.deps import CurrentUser, PaginationDep, PlanningServiceDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(prefix="/v1/plans", tags=["plans"], dependencies=[Depends(enforce_rate_limit)])


@router.post("/preview", response_model=PlanDraftResponse)
async def preview_plan(
    payload: WorkflowPlanRequest, user: CurrentUser, service: PlanningServiceDep
) -> PlanDraftResponse:
    """One LLM call. Returns a persisted preview or clarification questions."""
    return await service.preview(user.id, payload.instruction)


@router.get("", response_model=Page[PlanDraftResponse])
async def list_plans(
    user: CurrentUser, service: PlanningServiceDep, page: PaginationDep
) -> Page[PlanDraftResponse]:
    items, has_more = await service.list_drafts(user.id, limit=page.limit, offset=page.offset)
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/{plan_id}", response_model=PlanDraftResponse)
async def get_plan(
    plan_id: UUID, user: CurrentUser, service: PlanningServiceDep
) -> PlanDraftResponse:
    return await service.get(user.id, plan_id)


@router.post("/{plan_id}/clarify", response_model=PlanDraftResponse)
async def clarify_plan(
    plan_id: UUID,
    payload: PlanClarifyRequest,
    user: CurrentUser,
    service: PlanningServiceDep,
) -> PlanDraftResponse:
    """One additional LLM call with the stored questions and user answers."""
    return await service.clarify(user.id, plan_id, payload.answers)


@router.post("/{plan_id}/execute", response_model=PlanExecutionResponse)
async def execute_plan(
    plan_id: UUID, user: CurrentUser, service: PlanningServiceDep
) -> PlanExecutionResponse:
    """No LLM call: revalidate the stored plan and start a durable workflow."""
    return await service.execute(user.id, plan_id)


@router.delete("/{plan_id}", status_code=204, response_class=Response)
async def discard_plan(plan_id: UUID, user: CurrentUser, service: PlanningServiceDep) -> Response:
    await service.discard(user.id, plan_id)
    return Response(status_code=204)
