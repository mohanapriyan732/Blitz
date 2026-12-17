"""Device registration and management."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.contracts import DeviceCreate, DeviceResponse, Page
from app.deps import CurrentUser, DatabaseDep, PaginationDep
from app.errors import not_found
from app.rate_limit import enforce_rate_limit
from app.repositories import devices

router = APIRouter(
    prefix="/v1/devices", tags=["devices"], dependencies=[Depends(enforce_rate_limit)]
)


@router.get("", response_model=Page[DeviceResponse])
async def list_devices(
    user: CurrentUser, db: DatabaseDep, page: PaginationDep
) -> Page[DeviceResponse]:
    async with db.connection() as conn:
        items, has_more = await devices.list_page(
            conn, user.id, limit=page.limit, offset=page.offset
        )
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.post("", response_model=DeviceResponse, status_code=201)
async def register_device(
    payload: DeviceCreate, user: CurrentUser, db: DatabaseDep
) -> DeviceResponse:
    """Register a device. A duplicate FCM token is a 409."""
    async with db.connection() as conn:
        return await devices.create(conn, user.id, payload)


@router.delete("/{device_id}", status_code=204, response_class=Response)
async def unregister_device(device_id: UUID, user: CurrentUser, db: DatabaseDep) -> Response:
    """Deactivate a device and revoke its push token."""
    async with db.connection() as conn:
        removed = await devices.deactivate(conn, user.id, device_id)
    if not removed:
        raise not_found("Device")
    return Response(status_code=204)
