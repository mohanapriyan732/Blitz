"""Integration connection API and the OAuth browser callback."""

from html import escape
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.contracts import IntegrationAuthorizeResponse, IntegrationResponse
from app.deps import CurrentUser, IntegrationServiceDep
from app.errors import ApiError
from app.rate_limit import enforce_rate_limit

router = APIRouter(prefix="/v1/integrations", tags=["integrations"])

_RETURN_LINK = "blitz://integrations"


def _page(title: str, message: str, status: str) -> str:
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{escape(title)}</title></head>
<body style="font-family:sans-serif;background:#0B1017;color:#EAF0FA;padding:32px">
<h2>{escape(title)}</h2>
<p>{escape(message)}</p>
<p><a style="color:#5B8CFF" href="{_RETURN_LINK}?status={status}">Return to BLITZ</a></p>
</body></html>"""


@router.get(
    "", response_model=list[IntegrationResponse], dependencies=[Depends(enforce_rate_limit)]
)
async def list_integrations(
    user: CurrentUser, service: IntegrationServiceDep
) -> list[IntegrationResponse]:
    return await service.list(user.id)


@router.post(
    "/google/authorize",
    response_model=IntegrationAuthorizeResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
async def authorize_google(
    user: CurrentUser, service: IntegrationServiceDep
) -> IntegrationAuthorizeResponse:
    """Start OAuth. The returned URL is opened in the system browser."""
    return await service.authorize(user.id)


@router.get("/google/callback", response_class=HTMLResponse)
async def google_callback(
    service: IntegrationServiceDep,
    code: Annotated[str | None, Query(max_length=2048)] = None,
    state: Annotated[str | None, Query(max_length=200)] = None,
    error: Annotated[str | None, Query(max_length=100)] = None,
) -> HTMLResponse:
    """Browser redirect target. No JWT: identity comes from the single-use state."""
    if not state:
        return HTMLResponse(
            _page("Connection failed", "Missing authorization state.", "error"), 400
        )
    try:
        connected = await service.complete(state=state, code=code, error=error)
    except ApiError as exc:
        return HTMLResponse(_page("Connection failed", exc.detail, "error"), exc.status_code)
    return HTMLResponse(
        _page(
            "Google connected", f"{connected.external_email or 'Google'} is connected.", "connected"
        )
    )


@router.delete(
    "/{integration_id}",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(enforce_rate_limit)],
)
async def disconnect(
    integration_id: UUID, user: CurrentUser, service: IntegrationServiceDep
) -> Response:
    await service.disconnect(user.id, integration_id)
    return Response(status_code=204)
