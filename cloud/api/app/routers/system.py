"""Health and diagnostics endpoints (public, no user data)."""

from fastapi import APIRouter, Response

from app import APP_VERSION, SERVICE_NAME
from app.contracts import DatabaseHealthResponse, HealthResponse
from app.deps import DatabaseDep

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Liveness probe. Does not touch the database or AI providers."""
    return HealthResponse(status="ok", service=SERVICE_NAME, version=APP_VERSION)


@router.get("/health/database", response_model=DatabaseHealthResponse)
async def database_health(db: DatabaseDep, response: Response) -> DatabaseHealthResponse:
    """Database diagnostics: reachability, latency and pool usage.

    Returns 503 when the database cannot be reached. Never exposes the DSN.
    """
    latency_ms = await db.ping()
    stats = db.pool_stats()
    if latency_ms is None:
        response.status_code = 503
        return DatabaseHealthResponse(
            status="unavailable",
            database="down",
            latency_ms=None,
            pool_size=stats["size"],
            pool_idle=stats["idle"],
        )
    return DatabaseHealthResponse(
        status="ok",
        database="up",
        latency_ms=round(latency_ms, 2),
        pool_size=stats["size"],
        pool_idle=stats["idle"],
    )
