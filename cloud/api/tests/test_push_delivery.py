"""M9 durable push outbox: enqueue, claim, retry, dead-letter and token cleanup."""

import asyncio

from app.contracts import DeviceCreate, NotificationPreferencesUpdate
from app.repositories import devices, notification_preferences
from app.services.notifications import NotificationService
from app.services.push import FcmResult, PushService
from tests.push_fakes import FakeFcmTransport


async def make_device(conn, user_id, token, name="Phone"):
    return await devices.create(conn, user_id, DeviceCreate(device_name=name, fcm_token=token))


def build(db, settings, transport):
    push = PushService(db=db, settings=settings, transport=transport)
    return push, NotificationService(db, push)


async def delivery_rows(db, user_id):
    async with db.connection() as conn:
        return await conn.fetch(
            "select * from public.notification_deliveries where user_id = $1 order by created_at",
            user_id,
        )


async def test_emit_creates_one_delivery_per_device_and_dedupes_event(db, users, api_settings):
    transport = FakeFcmTransport()
    _, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        first = await make_device(conn, users["alice"], "token-a", "A")
        second = await make_device(conn, users["alice"], "token-b", "B")
        await make_device(conn, users["bob"], "token-c", "C")

    created = await service.emit(
        users["alice"], "workflow_completed", "Done", "ok", event_key="wf:1"
    )
    duplicate = await service.emit(
        users["alice"], "workflow_completed", "Done", "ok", event_key="wf:1"
    )
    assert created is not None and duplicate is None
    rows = await delivery_rows(db, users["alice"])
    assert {row["device_id"] for row in rows} == {first.id, second.id}


async def test_device_without_token_gets_no_delivery(db, users, api_settings):
    transport = FakeFcmTransport()
    _, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        await make_device(conn, users["alice"], None, "No token")
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")
    assert await delivery_rows(db, users["alice"]) == []


async def test_category_preference_blocks_enqueue(db, users, api_settings):
    transport = FakeFcmTransport()
    _, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        await make_device(conn, users["alice"], "token-a")
        await notification_preferences.update(
            conn,
            users["alice"],
            NotificationPreferencesUpdate(workflow_completed=False),
        )
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")
    await service.emit(users["alice"], "workflow_failed", "Failed", "bad")
    rows = await delivery_rows(db, users["alice"])
    assert len(rows) == 1  # only the failure category


async def test_tick_sends_minimal_payload_and_never_marks_read(db, users, api_settings):
    transport = FakeFcmTransport()
    push, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        await make_device(conn, users["alice"], "token-a")
    notification_id = await service.emit(
        users["alice"], "approval_required", "Approval", "secret details"
    )

    result = await push.tick()
    assert result.claimed == 1 and result.sent == 1
    assert transport.sent == ["token-a"]
    payload = transport.payloads[0]
    assert set(payload) == {"v", "notification_id", "type"}
    assert payload["notification_id"] == str(notification_id)
    assert "Approval" not in str(payload) and "secret details" not in str(payload)

    async with db.connection() as conn:
        read_at = await conn.fetchval(
            "select read_at from public.notifications where id = $1", notification_id
        )
        status = await conn.fetchval("select status from public.notification_deliveries")
    assert read_at is None  # FCM acceptance is not proof of reading
    assert status == "sent"


async def test_delivery_skipped_when_disabled_after_enqueue(db, users, api_settings):
    transport = FakeFcmTransport()
    push, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        await make_device(conn, users["alice"], "token-a")
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")
    async with db.connection() as conn:
        await notification_preferences.update(
            conn, users["alice"], NotificationPreferencesUpdate(push_enabled=False)
        )
    result = await push.tick()
    assert result.skipped == 1
    assert transport.sent == []


async def test_transient_failure_retries_with_backoff_then_dead_letters(db, users, api_settings):
    transport = FakeFcmTransport([FcmResult(ok=False, error="fcm timeout")] * 10)
    push, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        await make_device(conn, users["alice"], "token-a")
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")
    delivery_id = (await delivery_rows(db, users["alice"]))[0]["id"]

    for attempt in range(1, api_settings.push_max_attempts + 1):
        await push.tick()
        async with db.connection() as conn:
            row = await conn.fetchrow(
                "select status, attempts, next_attempt_at from public.notification_deliveries "
                "where id = $1",
                delivery_id,
            )
            await conn.execute(
                "update public.notification_deliveries set next_attempt_at = now() where id = $1",
                delivery_id,
            )
        assert row["attempts"] == attempt
        if attempt < api_settings.push_max_attempts:
            assert row["status"] == "retrying"
        else:
            assert row["status"] == "failed"


async def test_permanent_failure_clears_invalid_token(db, users, api_settings):
    transport = FakeFcmTransport(
        [FcmResult(ok=False, permanent=True, error="fcm permanent error (UNREGISTERED)")]
    )
    push, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        device = await make_device(conn, users["alice"], "dead-token")
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")

    result = await push.tick()
    assert result.failed == 1
    async with db.connection() as conn:
        token = await conn.fetchval("select fcm_token from public.devices where id = $1", device.id)
        status = await conn.fetchval("select status from public.notification_deliveries")
    assert token is None
    assert status == "failed"


async def test_concurrent_ticks_claim_each_delivery_once(db, users, api_settings):
    transport = FakeFcmTransport()
    push, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        await make_device(conn, users["alice"], "token-a")
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")

    results = await asyncio.gather(push.tick(), push.tick())
    assert sum(result.claimed for result in results) == 1
    assert sum(result.sent for result in results) == 1
    assert len(transport.sent) == 1


async def test_expired_lease_is_recovered(db, users, api_settings):
    transport = FakeFcmTransport()
    push, service = build(db, api_settings, transport)
    async with db.connection() as conn:
        await make_device(conn, users["alice"], "token-a")
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")
    async with db.connection() as conn:
        await conn.execute(
            "update public.notification_deliveries set status = 'sending', "
            "lease_expires_at = now() - interval '1 minute'"
        )
    result = await push.tick()
    assert result.sent == 1


async def test_push_enqueue_failure_does_not_lose_notification(db, users):
    class BrokenPush:
        async def enqueue(self, conn, notification):
            raise RuntimeError("push backend down")

    service = NotificationService(db, BrokenPush())
    created = await service.emit(users["alice"], "workflow_completed", "Done", "ok")
    assert created is not None
    async with db.connection() as conn:
        count = await conn.fetchval(
            "select count(*) from public.notifications where user_id = $1", users["alice"]
        )
    assert count == 1


async def test_disabled_transport_claims_nothing(db, users, api_settings):
    class Disabled:
        enabled = False

        async def send(self, token, data):
            raise AssertionError("must not send")

        async def aclose(self):
            return None

    push, service = build(db, api_settings, Disabled())
    async with db.connection() as conn:
        await make_device(conn, users["alice"], "token-a")
    await service.emit(users["alice"], "workflow_completed", "Done", "ok")
    result = await push.tick()
    assert result.claimed == 0
    async with db.connection() as conn:
        status = await conn.fetchval("select status from public.notification_deliveries")
    assert status == "queued"
