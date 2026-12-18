"""Authenticated automation management."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.contracts import (
    AutomationCreate,
    AutomationResponse,
    AutomationUpdate,
    Page,
    ScheduledOccurrenceResponse,
)
from app.deps import CurrentUser, PaginationDep, SchedulerDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/automations",
    tags=["automations"],
    dependencies=[Depends(enforce_rate_limit)],
)


@router.post("", response_model=AutomationResponse, status_code=201)
async def create_automation(
    payload: AutomationCreate, user: CurrentUser, service: SchedulerDep
) -> AutomationResponse:
    return await service.create(user.id, payload)


@router.get("", response_model=Page[AutomationResponse])
async def list_automations(
    user: CurrentUser, service: SchedulerDep, page: PaginationDep
) -> Page[AutomationResponse]:
    items, has_more = await service.list(user.id, limit=page.limit, offset=page.offset)
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/{automation_id}", response_model=AutomationResponse)
async def get_automation(
    automation_id: UUID, user: CurrentUser, service: SchedulerDep
) -> AutomationResponse:
    return await service.get(user.id, automation_id)


@router.put("/{automation_id}", response_model=AutomationResponse)
async def update_automation(
    automation_id: UUID,
    payload: AutomationUpdate,
    user: CurrentUser,
    service: SchedulerDep,
) -> AutomationResponse:
    return await service.update(user.id, automation_id, payload)


@router.post("/{automation_id}/pause", response_model=AutomationResponse)
async def pause_automation(
    automation_id: UUID, user: CurrentUser, service: SchedulerDep
) -> AutomationResponse:
    await service.pause(user.id, automation_id)
    return await service.get(user.id, automation_id)


@router.post("/{automation_id}/resume", response_model=AutomationResponse)
async def resume_automation(
    automation_id: UUID, user: CurrentUser, service: SchedulerDep
) -> AutomationResponse:
    await service.resume(user.id, automation_id)
    return await service.get(user.id, automation_id)


@router.post("/{automation_id}/cancel", status_code=204)
async def cancel_automation(automation_id: UUID, user: CurrentUser, service: SchedulerDep) -> None:
    await service.cancel(user.id, automation_id)


@router.get("/{automation_id}/occurrences", response_model=Page[ScheduledOccurrenceResponse])
async def list_occurrences(
    automation_id: UUID,
    user: CurrentUser,
    service: SchedulerDep,
    page: PaginationDep,
) -> Page[ScheduledOccurrenceResponse]:
    items, has_more = await service.occurrences(
        user.id, automation_id, limit=page.limit, offset=page.offset
    )
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)
