"""Authenticated in-app notifications."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.contracts import (
    NotificationPreferencesResponse,
    NotificationPreferencesUpdate,
    NotificationResponse,
    Page,
)
from app.deps import CurrentUser, NotificationServiceDep, PaginationDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/notifications",
    tags=["notifications"],
    dependencies=[Depends(enforce_rate_limit)],
)


def _response(record) -> NotificationResponse:
    return NotificationResponse(
        id=record.id,
        type=record.type,
        title=record.title,
        body=record.body,
        workflow_id=record.workflow_id,
        workflow_execution_id=record.workflow_execution_id,
        automation_id=record.automation_id,
        approval_id=record.approval_id,
        read_at=record.read_at,
        created_at=record.created_at,
    )


@router.get("", response_model=Page[NotificationResponse])
async def list_notifications(
    user: CurrentUser,
    service: NotificationServiceDep,
    page: PaginationDep,
    unread_only: bool = False,
) -> Page[NotificationResponse]:
    records, has_more = await service.list(
        user.id, limit=page.limit, offset=page.offset, unread_only=unread_only
    )
    return Page(
        items=[_response(record) for record in records],
        limit=page.limit,
        offset=page.offset,
        has_more=has_more,
    )


@router.get("/preferences", response_model=NotificationPreferencesResponse)
async def get_preferences(
    user: CurrentUser, service: NotificationServiceDep
) -> NotificationPreferencesResponse:
    """Server-side preferences, consistent across devices."""
    return await service.preferences(user.id)


@router.patch("/preferences", response_model=NotificationPreferencesResponse)
async def update_preferences(
    payload: NotificationPreferencesUpdate,
    user: CurrentUser,
    service: NotificationServiceDep,
) -> NotificationPreferencesResponse:
    return await service.update_preferences(user.id, payload)


@router.get("/{notification_id}", response_model=NotificationResponse)
async def get_notification(
    notification_id: UUID, user: CurrentUser, service: NotificationServiceDep
) -> NotificationResponse:
    return _response(await service.get(user.id, notification_id))


@router.post("/{notification_id}/read", response_model=NotificationResponse)
async def mark_read(
    notification_id: UUID, user: CurrentUser, service: NotificationServiceDep
) -> NotificationResponse:
    return _response(await service.mark_read(user.id, notification_id))


@router.post("/read-all")
async def mark_all_read(user: CurrentUser, service: NotificationServiceDep) -> dict[str, int]:
    return {"marked": await service.mark_all_read(user.id)}
