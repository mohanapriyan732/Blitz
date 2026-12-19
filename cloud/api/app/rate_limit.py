"""Rate-limit-ready architecture.

The limiter is a protocol with one real implementation for now: a fixed
window per key, held in process memory. That is correct for a single API
instance and is explicitly *not* a distributed guarantee - a multi-instance
deployment needs a shared backend (PostgreSQL or Redis) before these limits
can be trusted globally. The dependency boundary is what makes that swap
local.
"""

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Protocol

from fastapi import Depends, Request

from app.auth import AuthenticatedUser, get_current_user
from app.db import Database
from app.errors import ApiError, ErrorCode


class RateLimiter(Protocol):
    async def check(self, key: str) -> None:
        """Raise ApiError(429) when the key exceeded its budget."""


class InMemoryFixedWindowRateLimiter:
    def __init__(
        self,
        limit: int,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be positive")
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> None:
        now = self._clock()
        async with self._lock:
            started, count = self._windows.get(key, (now, 0))
            if now - started >= self._window:
                started, count = now, 0
            count += 1
            self._windows[key] = (started, count)
            if len(self._windows) > 10_000:
                self._windows = {
                    k: v for k, v in self._windows.items() if now - v[0] < self._window
                }
        if count > self._limit:
            retry_after = max(1, int(self._window - (now - started)))
            raise ApiError(
                429,
                ErrorCode.RATE_LIMITED,
                "Too many requests",
                headers={"Retry-After": str(retry_after)},
            )


async def enforce_rate_limit(
    request: Request,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    await limiter.check(str(user.id))


class PostgresFixedWindowRateLimiter:
    """Fixed window in PostgreSQL: correct across multiple API instances.

    One atomic upsert per check; no in-memory state. Expired windows are
    cleaned opportunistically when a new window row is created.
    """

    def __init__(
        self,
        db: Database,
        limit: int,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be positive")
        if window_seconds < 1:
            raise ValueError("window_seconds must be positive")
        self._db = db
        self._limit = limit
        self._window = window_seconds
        self._clock = clock

    async def check(self, key: str) -> None:
        now = self._clock()
        window_start = datetime.fromtimestamp(int(now // self._window) * self._window, UTC)
        async with self._db.transaction() as conn:
            count = await conn.fetchval(
                """
                insert into public.rate_limit_windows (key, window_start, count)
                values ($1, $2, 1)
                on conflict (key, window_start) do update
                   set count = rate_limit_windows.count + 1
                returning count
                """,
                key[:200],
                window_start,
            )
            if count == 1:
                await conn.execute(
                    """
                    delete from public.rate_limit_windows
                     where ctid in (
                       select ctid from public.rate_limit_windows
                        where window_start < $1
                        limit 500
                     )
                    """,
                    window_start,
                )
        if count > self._limit:
            retry_after = max(1, int(self._window - (now % self._window)))
            raise ApiError(
                429,
                ErrorCode.RATE_LIMITED,
                "Too many requests",
                headers={"Retry-After": str(retry_after)},
            )
