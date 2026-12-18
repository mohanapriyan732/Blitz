"""Workflow planning, lifecycle and execution history."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.contracts import (
    Page,
    WorkflowCreate,
    WorkflowDetailResponse,
    WorkflowExecutionResponse,
    WorkflowPlanRequest,
    WorkflowPlanResponse,
    WorkflowResponse,
)
from app.deps import CurrentUser, PaginationDep, WorkflowServiceDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/workflows", tags=["workflows"], dependencies=[Depends(enforce_rate_limit)]
)


@router.post("/plan", response_model=WorkflowPlanResponse)
async def plan_workflow(
    payload: WorkflowPlanRequest, user: CurrentUser, service: WorkflowServiceDep
) -> WorkflowPlanResponse:
    """Propose a validated plan. Never executes anything."""
    return await service.plan(user.id, payload.instruction)


@router.post("", response_model=WorkflowResponse, status_code=201)
async def create_workflow(
    payload: WorkflowCreate, user: CurrentUser, service: WorkflowServiceDep
) -> WorkflowResponse:
    """Persist a re-validated plan as a ready workflow."""
    return await service.create(user.id, payload)


@router.get("", response_model=Page[WorkflowResponse])
async def list_workflows(
    user: CurrentUser, service: WorkflowServiceDep, page: PaginationDep
) -> Page[WorkflowResponse]:
    items, has_more = await service.list_workflows(user.id, limit=page.limit, offset=page.offset)
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/{workflow_id}", response_model=WorkflowDetailResponse)
async def get_workflow(
    workflow_id: UUID, user: CurrentUser, service: WorkflowServiceDep
) -> WorkflowDetailResponse:
    return await service.detail(user.id, workflow_id)


@router.post("/{workflow_id}/start", response_model=WorkflowExecutionResponse)
async def start_workflow(
    workflow_id: UUID, user: CurrentUser, service: WorkflowServiceDep
) -> WorkflowExecutionResponse:
    return await service.start(user.id, workflow_id)


@router.post("/{workflow_id}/pause", response_model=WorkflowExecutionResponse)
async def pause_workflow(
    workflow_id: UUID, user: CurrentUser, service: WorkflowServiceDep
) -> WorkflowExecutionResponse:
    return await service.pause(user.id, workflow_id)


@router.post("/{workflow_id}/resume", response_model=WorkflowExecutionResponse)
async def resume_workflow(
    workflow_id: UUID, user: CurrentUser, service: WorkflowServiceDep
) -> WorkflowExecutionResponse:
    return await service.resume(user.id, workflow_id)


@router.post("/{workflow_id}/cancel", status_code=204, response_class=Response)
async def cancel_workflow(
    workflow_id: UUID, user: CurrentUser, service: WorkflowServiceDep
) -> Response:
    await service.cancel(user.id, workflow_id)
    return Response(status_code=204)


@router.get("/{workflow_id}/executions", response_model=Page[WorkflowExecutionResponse])
async def list_executions(
    workflow_id: UUID,
    user: CurrentUser,
    service: WorkflowServiceDep,
    page: PaginationDep,
) -> Page[WorkflowExecutionResponse]:
    items, has_more = await service.executions(
        user.id, workflow_id, limit=page.limit, offset=page.offset
    )
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)
