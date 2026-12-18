"""Signed internal dispatch endpoint tests (real PostgreSQL replay protection)."""

import asyncio
from dataclasses import replace

from tests.signed import signed_headers

SECRET = "dispatch-secret"


async def test_valid_signed_dispatch(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        response = await api.post(
            "/internal/dispatch/tick",
            headers=signed_headers(SECRET, path="/internal/dispatch/tick"),
            json={},
        )
    assert response.status_code == 200
    assert response.json()["claimed"] == 0


async def test_invalid_signature(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        response = await api.post(
            "/internal/dispatch/tick",
            headers=signed_headers("wrong", path="/internal/dispatch/tick"),
            json={},
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_SIGNATURE"


async def test_modified_body_digest(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        headers = signed_headers(SECRET, path="/internal/dispatch/tick")
        headers["X-Dispatch-Body-Digest"] = "0" * 64
        response = await api.post("/internal/dispatch/tick", headers=headers, json={})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "BODY_DIGEST_MISMATCH"


async def test_expired_timestamp(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        response = await api.post(
            "/internal/dispatch/tick",
            headers=signed_headers(SECRET, path="/internal/dispatch/tick", timestamp=1),
            json={},
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "STALE_REQUEST"


async def test_duplicate_nonce(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        headers = signed_headers(SECRET, path="/internal/dispatch/tick", nonce="fixed-1")
        first = await api.post("/internal/dispatch/tick", headers=headers, json={})
        second = await api.post("/internal/dispatch/tick", headers=headers, json={})
    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "REPLAYED_NONCE"


async def test_missing_secret(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret="")
    async with api_client_factory(settings=settings) as api:
        response = await api.post(
            "/internal/dispatch/tick",
            headers=signed_headers(SECRET, path="/internal/dispatch/tick"),
            json={},
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SIGNING_SECRET_MISSING"


async def test_concurrent_replay_only_one_succeeds(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        headers = signed_headers(SECRET, path="/internal/dispatch/tick", nonce="race-1")
        results = await asyncio.gather(
            *[api.post("/internal/dispatch/tick", headers=headers, json={}) for _ in range(4)]
        )
    statuses = sorted(result.status_code for result in results)
    assert statuses == [200, 409, 409, 409]


async def test_rate_limit_on_internal_endpoint(api_client_factory, api_settings):
    from app.rate_limit import InMemoryFixedWindowRateLimiter

    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    limiter = InMemoryFixedWindowRateLimiter(limit=2)
    async with api_client_factory(settings=settings, rate_limiter=limiter) as api:
        responses = []
        for _ in range(3):
            responses.append(
                await api.post(
                    "/internal/dispatch/tick",
                    headers=signed_headers(SECRET, path="/internal/dispatch/tick"),
                    json={},
                )
            )
    assert [r.status_code for r in responses] == [200, 200, 429]


async def test_dispatch_batch_limit_is_bounded(db, users, api_settings):
    from app.scheduling.service import SchedulerService
    from app.services.notifications import NotificationService
    from tests.workflow_helpers import grant, seed_workflow, step_spec

    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    async with db.connection() as conn:
        for index in range(3):
            await conn.execute(
                """
                insert into public.automations
                    (user_id, workflow_id, title, kind, schedule, timezone, next_run_at,
                     misfire_policy)
                values ($1, $2, $3, 'recurring', $4, 'UTC',
                        now() - interval '1 second', 'catch_up')
                """,
                users["alice"],
                workflow.id,
                f"Automation {index}",
                {"freq": "daily", "hour": 12, "minute": 0, "interval": 1},
            )
    settings = replace(api_settings, dispatch_batch_size=1)
    service = SchedulerService(db=db, settings=settings, notifier=NotificationService(db))
    result = await service.dispatch(worker_id="bounded")
    assert result.claimed == 1
    assert result.dispatched == 1
