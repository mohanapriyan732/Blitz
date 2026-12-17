"""Async PostgreSQL access lifecycle.

The pool is created lazily and its absence is never hidden: when the database
cannot be reached, ``DatabaseUnavailable`` is raised and the API maps it to a
503. The FastAPI process stays up so liveness and diagnostics still work.

Free-tier / pooler note: ``statement_cache_size`` defaults to 0 so the service
works through a PgBouncer transaction pooler (Supabase pooler). Direct
connections may raise it for performance.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from app.config import Settings

logger = logging.getLogger("blitz.db")

# Failures that mean "the database is unreachable", not "the query is wrong".
_CONNECTION_ERRORS = (
    OSError,
    asyncpg.InterfaceError,
    asyncpg.PostgresConnectionError,
    asyncpg.InternalClientError,
)


class DatabaseUnavailable(RuntimeError):
    """The database cannot be reached; the API maps this to HTTP 503."""


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Decode JSON/JSONB to Python objects instead of raw strings."""
    for type_name in ("json", "jsonb"):
        await conn.set_type_codec(
            type_name,
            encoder=json.dumps,
            decoder=json.loads,
            schema="pg_catalog",
        )


class Database:
    def __init__(
        self,
        dsn: str,
        *,
        min_size: int = 1,
        max_size: int = 5,
        command_timeout: float = 10.0,
        acquire_timeout: float = 5.0,
        statement_cache_size: int = 0,
        retry_seconds: float = 5.0,
    ) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._command_timeout = command_timeout
        self._acquire_timeout = acquire_timeout
        self._statement_cache_size = statement_cache_size
        self._retry_seconds = retry_seconds
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()
        self._last_attempt: float | None = None

    @classmethod
    def from_settings(cls, settings: Settings | None) -> "Database":
        if settings is None:
            return cls("")
        return cls(
            settings.database_url,
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
            command_timeout=settings.db_command_timeout,
            acquire_timeout=settings.db_acquire_timeout,
            statement_cache_size=settings.db_statement_cache_size,
            retry_seconds=settings.db_retry_seconds,
        )

    @property
    def is_configured(self) -> bool:
        return bool(self._dsn)

    async def start(self) -> None:
        """Warm the pool. Failure is logged, not raised: degrade, don't crash."""
        try:
            await self._ensure_pool()
        except DatabaseUnavailable as exc:
            logger.warning("database unavailable at startup: %s", exc)

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()

    async def _ensure_pool(self) -> asyncpg.Pool:
        if self._pool is not None:
            return self._pool
        if not self._dsn:
            raise DatabaseUnavailable("DATABASE_URL is not configured")

        async with self._lock:
            if self._pool is not None:
                return self._pool
            now = time.monotonic()
            if self._last_attempt is not None and now - self._last_attempt < self._retry_seconds:
                raise DatabaseUnavailable("database connection is cooling down")
            self._last_attempt = now
            try:
                self._pool = await asyncpg.create_pool(
                    dsn=self._dsn,
                    min_size=self._min_size,
                    max_size=self._max_size,
                    command_timeout=self._command_timeout,
                    timeout=self._acquire_timeout,
                    statement_cache_size=self._statement_cache_size,
                    server_settings={"application_name": "blitz-api"},
                    init=_init_connection,
                )
            except _CONNECTION_ERRORS as exc:
                raise DatabaseUnavailable("database connection failed") from exc
            except (ValueError, asyncpg.PostgresError) as exc:
                raise DatabaseUnavailable("database configuration is invalid") from exc
            logger.info("database pool ready")
            return self._pool

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[asyncpg.Connection]:
        pool = await self._ensure_pool()
        try:
            conn = await pool.acquire()
        except _CONNECTION_ERRORS + (asyncpg.PostgresError,) as exc:
            raise DatabaseUnavailable("database connection unavailable") from exc
        try:
            yield conn
        finally:
            await pool.release(conn)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[asyncpg.Connection]:
        async with self.connection() as conn:
            async with conn.transaction():
                yield conn

    async def ping(self) -> float | None:
        """Latency in milliseconds, or None when the database is unavailable."""
        started = time.perf_counter()
        try:
            async with self.connection() as conn:
                await conn.fetchval("select 1")
        except DatabaseUnavailable:
            return None
        return (time.perf_counter() - started) * 1000

    def pool_stats(self) -> dict[str, int | None]:
        pool = self._pool
        if pool is None:
            return {"size": None, "idle": None}
        return {"size": pool.get_size(), "idle": pool.get_idle_size()}
