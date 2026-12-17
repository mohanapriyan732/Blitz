"""BLITZ FastAPI application.

M2 scope: Supabase JWT authentication, PostgreSQL-backed profile/device/
conversation/message/memory APIs. No LLM responses, agents, scheduler or
Android code.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import APP_VERSION
from app.config import Settings, get_settings
from app.db import Database
from app.errors import register_exception_handlers
from app.middleware import register_middlewares
from app.rate_limit import InMemoryFixedWindowRateLimiter, RateLimiter
from app.routers import conversations, devices, identity, memories, messages, system

logger = logging.getLogger("blitz.api")

DEFAULT_RATE_LIMIT = 120
DEFAULT_MAX_BODY_BYTES = 1_048_576


def create_app(
    *,
    settings: Settings | None = None,
    database: Database | None = None,
    rate_limiter: RateLimiter | None = None,
) -> FastAPI:
    """Application factory.

    Injected dependencies exist for tests and embedded use; production calls
    ``create_app()`` and resolves everything from the environment.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            resolved = settings or get_settings()
        except RuntimeError as exc:
            # Keep liveness available; data endpoints will fail closed.
            logger.error("configuration incomplete: %s", exc)
            resolved = None

        app.state.settings = resolved
        db = database or Database.from_settings(resolved)
        app.state.database = db
        app.state.rate_limiter = rate_limiter or InMemoryFixedWindowRateLimiter(
            resolved.rate_limit_per_minute if resolved else DEFAULT_RATE_LIMIT
        )
        app.state.max_request_body_bytes = (
            resolved.max_request_body_bytes if resolved else DEFAULT_MAX_BODY_BYTES
        )

        await db.start()
        try:
            yield
        finally:
            await db.close()

    app = FastAPI(
        title="BLITZ API",
        version=APP_VERSION,
        description="Personal autonomous assistant cloud API.",
        lifespan=lifespan,
    )

    if settings is not None:
        # Auth dependencies resolve settings through get_settings(); make the
        # injected configuration authoritative instead of re-reading the env.
        app.dependency_overrides[get_settings] = lambda: settings

    register_exception_handlers(app)
    register_middlewares(app)

    app.include_router(system.router)
    app.include_router(identity.router)
    app.include_router(devices.router)
    app.include_router(conversations.router)
    app.include_router(messages.router)
    app.include_router(memories.router)
    return app


app = create_app()
