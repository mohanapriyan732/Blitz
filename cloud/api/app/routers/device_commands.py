"""Authenticated device command APIs (cloud contract for future Android client)."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.contracts import (
    DeviceAckRequest,
    DeviceCommandCreate,
    DeviceCommandResponse,
    Page,
)
from app.deps import (
    CurrentUser,
    DeviceCommandServiceDep,
    NotificationServiceDep,
    PaginationDep,
)
from app.rate_limit import enforce_rate_limit

logger = logging.getLogger("blitz.device_commands")

router = APIRouter(
    prefix="/v1/devices/commands",
    tags=["device-commands"],
    dependencies=[Depends(enforce_rate_limit)],
)


def _response(record) -> DeviceCommandResponse:
    return DeviceCommandResponse(
        id=record.id,
        device_id=record.device_id,
        tool_id=record.tool_id,
        tool_version=record.tool_version,
        payload=record.payload,
        status=record.status,
        idempotency_key=record.idempotency_key,
        expires_at=record.expires_at,
        delivered_at=record.delivered_at,
        acked_at=record.acked_at,
        result=record.result,
        error_category=record.error_category,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.post("", response_model=DeviceCommandResponse, status_code=201)
async def create_command(
    payload: DeviceCommandCreate, user: CurrentUser, service: DeviceCommandServiceDep
) -> DeviceCommandResponse:
    return _response(await service.create(user.id, payload))


@router.get("", response_model=Page[DeviceCommandResponse])
async def list_commands(
    user: CurrentUser,
    service: DeviceCommandServiceDep,
    page: PaginationDep,
    device_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[str | None, Query(max_length=30)] = None,
) -> Page[DeviceCommandResponse]:
    records, has_more = await service.list(
        user.id, limit=page.limit, offset=page.offset, device_id=device_id, status=status
    )
    return Page(
        items=[_response(record) for record in records],
        limit=page.limit,
        offset=page.offset,
        has_more=has_more,
    )


@router.post("/poll", response_model=list[DeviceCommandResponse])
async def poll_commands(
    user: CurrentUser,
    service: DeviceCommandServiceDep,
    device_id: Annotated[UUID, Query()],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[DeviceCommandResponse]:
    return [
        _response(record)
        for record in await service.poll(user.id, device_id=device_id, limit=limit)
    ]


@router.get("/{command_id}", response_model=DeviceCommandResponse)
async def get_command(
    command_id: UUID, user: CurrentUser, service: DeviceCommandServiceDep
) -> DeviceCommandResponse:
    return _response(await service.get(user.id, command_id))


@router.post("/{command_id}/ack", response_model=DeviceCommandResponse)
async def acknowledge_command(
    command_id: UUID,
    payload: DeviceAckRequest,
    user: CurrentUser,
    service: DeviceCommandServiceDep,
    notifier: NotificationServiceDep,
    device_id: Annotated[UUID, Query()],
) -> DeviceCommandResponse:
    result = await service.acknowledge(user.id, command_id, device_id, payload)
    if result.error_category:
        # Device problems are the one real producer of the system_alert
        # category. Notification failure must never fail the ack itself.
        try:
            await notifier.emit(
                user.id,
                "system_alert",
                "Device action failed",
                f"{result.tool_id} failed on your device ({result.error_category}).",
                event_key=f"system_alert:{result.id}",
                workflow_execution_id=result.workflow_execution_id,
            )
        except Exception:
            logger.warning("device failure notification failed")
    return _response(result)
