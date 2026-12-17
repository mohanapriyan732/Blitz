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
from typing import Annotated, Protocol

from fastapi import Depends, Request

from app.auth import AuthenticatedUser, get_current_user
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
