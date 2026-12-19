"""Long-running projects: durable task graph, user controls and bounded progress."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.contracts import (
    Page,
    ProjectCreate,
    ProjectMilestoneCreate,
    ProjectNoteCreate,
    ProjectResponse,
    ProjectTaskCreate,
    ProjectTaskNote,
    ProjectUpdate,
    ProjectVerifyRequest,
)
from app.deps import CurrentUser, PaginationDep, ProjectServiceDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/projects", tags=["projects"], dependencies=[Depends(enforce_rate_limit)]
)


@router.post("", response_model=ProjectResponse, status_code=201)
async def create_project(
    payload: ProjectCreate, user: CurrentUser, service: ProjectServiceDep
) -> ProjectResponse:
    return await service.create(user.id, payload)


@router.get("", response_model=Page[ProjectResponse])
async def list_projects(
    user: CurrentUser, service: ProjectServiceDep, page: PaginationDep
) -> Page[ProjectResponse]:
    items, has_more = await service.list(user.id, limit=page.limit, offset=page.offset)
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: UUID, user: CurrentUser, service: ProjectServiceDep
) -> ProjectResponse:
    return await service.get(user.id, project_id)


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: UUID,
    payload: ProjectUpdate,
    user: CurrentUser,
    service: ProjectServiceDep,
) -> ProjectResponse:
    return await service.update(user.id, project_id, payload)


@router.post("/{project_id}/pause", response_model=ProjectResponse)
async def pause_project(
    project_id: UUID, user: CurrentUser, service: ProjectServiceDep
) -> ProjectResponse:
    return await service.set_status(user.id, project_id, "paused")


@router.post("/{project_id}/resume", response_model=ProjectResponse)
async def resume_project(
    project_id: UUID, user: CurrentUser, service: ProjectServiceDep
) -> ProjectResponse:
    return await service.set_status(user.id, project_id, "active")


@router.post("/{project_id}/cancel", response_model=ProjectResponse)
async def cancel_project(
    project_id: UUID, user: CurrentUser, service: ProjectServiceDep
) -> ProjectResponse:
    return await service.set_status(user.id, project_id, "cancelled")


@router.post("/{project_id}/verify", response_model=ProjectResponse)
async def verify_project(
    project_id: UUID,
    payload: ProjectVerifyRequest,
    user: CurrentUser,
    service: ProjectServiceDep,
) -> ProjectResponse:
    """The user confirms the written criteria were met; never inferred."""
    return await service.verify(user.id, project_id, payload.note)


@router.post("/{project_id}/milestones", response_model=ProjectResponse)
async def add_milestone(
    project_id: UUID,
    payload: ProjectMilestoneCreate,
    user: CurrentUser,
    service: ProjectServiceDep,
) -> ProjectResponse:
    return await service.add_milestone(user.id, project_id, payload)


@router.post("/{project_id}/tasks", response_model=ProjectResponse)
async def add_task(
    project_id: UUID,
    payload: ProjectTaskCreate,
    user: CurrentUser,
    service: ProjectServiceDep,
) -> ProjectResponse:
    return await service.add_task(user.id, project_id, payload)


@router.post("/{project_id}/tasks/{task_id}/approve", response_model=ProjectResponse)
async def approve_task(
    project_id: UUID, task_id: UUID, user: CurrentUser, service: ProjectServiceDep
) -> ProjectResponse:
    return await service.approve_task(user.id, project_id, task_id)


@router.post("/{project_id}/tasks/{task_id}/complete", response_model=ProjectResponse)
async def complete_task(
    project_id: UUID,
    task_id: UUID,
    payload: ProjectTaskNote,
    user: CurrentUser,
    service: ProjectServiceDep,
) -> ProjectResponse:
    return await service.complete_task(user.id, project_id, task_id, payload.note)


@router.post("/{project_id}/tasks/{task_id}/retry", response_model=ProjectResponse)
async def retry_task(
    project_id: UUID, task_id: UUID, user: CurrentUser, service: ProjectServiceDep
) -> ProjectResponse:
    return await service.retry_task(user.id, project_id, task_id)


@router.post("/{project_id}/notes", response_model=ProjectResponse)
async def add_note(
    project_id: UUID,
    payload: ProjectNoteCreate,
    user: CurrentUser,
    service: ProjectServiceDep,
) -> ProjectResponse:
    """Append project memory (decisions, context) to the durable event log."""
    return await service.add_note(user.id, project_id, payload.detail)
