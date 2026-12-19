"""Privacy lifecycle: export my data, delete my account."""

from typing import Any

from fastapi import APIRouter, Depends, Response

from app.contracts import AccountDeleteRequest
from app.deps import CurrentUser, PrivacyServiceDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/privacy", tags=["privacy"], dependencies=[Depends(enforce_rate_limit)]
)


@router.get("/export")
async def export_my_data(user: CurrentUser, service: PrivacyServiceDep) -> dict[str, Any]:
    """A JSON export of the caller's data (bounded, no secrets or tokens)."""
    return await service.export(user.id)


@router.delete("/account", status_code=204, response_class=Response)
async def delete_my_account(
    payload: AccountDeleteRequest,
    user: CurrentUser,
    service: PrivacyServiceDep,
) -> Response:
    """Revoke integrations and delete the auth user (cascades all app data)."""
    await service.delete_account(user.id)
    return Response(status_code=204)
