"""BLITZ FastAPI application.

M1 scope: health endpoint, authenticated identity endpoint, JWT verification.
No agent, tool or database access is implemented yet.
"""

from typing import Annotated

from fastapi import Depends, FastAPI

from app.auth import AuthenticatedUser, get_current_user
from app.contracts import HealthResponse, MeResponse

SERVICE_NAME = "blitz-api"
APP_VERSION = "0.1.0"

app = FastAPI(
    title="BLITZ API",
    version=APP_VERSION,
    description="Personal autonomous assistant cloud API.",
)


@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    """Liveness probe. Does not touch the database or AI providers."""
    return HealthResponse(status="ok", service=SERVICE_NAME, version=APP_VERSION)


@app.get("/v1/me", response_model=MeResponse, tags=["identity"])
async def me(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> MeResponse:
    """Return the authenticated caller's identity, derived only from the JWT."""
    return MeResponse(user_id=user.id, email=user.email, role=user.role)
