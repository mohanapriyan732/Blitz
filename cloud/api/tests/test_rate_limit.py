"""M16 durable rate limiter: shared across instances, atomic under concurrency."""

import asyncio

import pytest

from app.errors import ApiError
from app.rate_limit import PostgresFixedWindowRateLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now


async def test_limit_is_shared_across_instances(db):
    clock = Clock()
    first = PostgresFixedWindowRateLimiter(db, 2, 60, clock)
    second = PostgresFixedWindowRateLimiter(db, 2, 60, clock)
    await first.check("shared-a")
    await second.check("shared-a")
    with pytest.raises(ApiError) as caught:
        await first.check("shared-a")
    assert caught.value.status_code == 429
    assert caught.value.headers["Retry-After"]


async def test_keys_are_isolated(db):
    clock = Clock()
    limiter = PostgresFixedWindowRateLimiter(db, 1, 60, clock)
    await limiter.check("key-a")
    await limiter.check("key-b")  # independent budget


async def test_window_resets(db):
    clock = Clock()
    limiter = PostgresFixedWindowRateLimiter(db, 1, 60, clock)
    await limiter.check("window-a")
    with pytest.raises(ApiError):
        await limiter.check("window-a")
    clock.now += 61
    await limiter.check("window-a")


async def test_concurrent_checks_are_atomic(db):
    clock = Clock()
    limiter = PostgresFixedWindowRateLimiter(db, 3, 60, clock)
    results = await asyncio.gather(
        *[limiter.check("concurrent-a") for _ in range(10)],
        return_exceptions=True,
    )
    successes = [result for result in results if not isinstance(result, Exception)]
    failures = [result for result in results if isinstance(result, Exception)]
    assert len(successes) == 3
    assert len(failures) == 7
    assert all(isinstance(failure, ApiError) for failure in failures)


async def test_old_windows_are_cleaned_up(db):
    clock = Clock()
    limiter = PostgresFixedWindowRateLimiter(db, 5, 60, clock)
    await limiter.check("cleanup-a")
    clock.now += 600  # ten windows later
    await limiter.check("cleanup-a")
    async with db.connection() as conn:
        remaining = await conn.fetchval(
            "select count(*) from public.rate_limit_windows where key = $1",
            "cleanup-a",
        )
    assert remaining == 1
