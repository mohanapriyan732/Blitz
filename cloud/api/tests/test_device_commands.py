"""Device command contract tests (real PostgreSQL)."""

import pytest

from app.contracts import DeviceAckRequest, DeviceCommandCreate
from app.services.device_commands import DeviceCommandService


async def create_device(db, user_id, name: str, token: str):
    async with db.connection() as conn:
        return await conn.fetchrow(
            """
            insert into public.devices (user_id, device_name, fcm_token)
            values ($1, $2, $3)
            returning id
            """,
            user_id,
            name,
            token,
        )


def service(db, settings):
    return DeviceCommandService(db=db, settings=settings)


async def test_create_and_no_false_execution(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-1")
    svc = service(db, api_settings)
    command = await svc.create(
        users["alice"],
        DeviceCommandCreate(
            device_id=device["id"],
            tool_id="device.reminder.create",
            payload={"title": "Drink water"},
            idempotency_key="cmd-1",
        ),
    )
    assert command.status == "pending"
    assert command.acked_at is None

    fetched = await svc.get(users["alice"], command.id)
    assert fetched.status == "pending"


async def test_ownership_validation(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-2")
    svc = service(db, api_settings)
    with pytest.raises(Exception) as exc:
        await svc.create(
            users["bob"],
            DeviceCommandCreate(
                device_id=device["id"],
                tool_id="device.reminder.create",
                payload={"title": "x"},
                idempotency_key="cmd-bob",
            ),
        )
    assert getattr(exc.value, "status_code", None) == 404


async def test_poll_claims_only_for_own_device(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-3")
    svc = service(db, api_settings)
    await svc.create(
        users["alice"],
        DeviceCommandCreate(
            device_id=device["id"],
            tool_id="device.timer.create",
            payload={"seconds": 10},
            idempotency_key="cmd-poll",
        ),
    )
    claimed = await svc.poll(users["alice"], device_id=device["id"], limit=10)
    assert len(claimed) == 1
    assert claimed[0].status == "claimed"
    assert (await svc.poll(users["alice"], device_id=device["id"], limit=10)) == []


async def test_ack_and_duplicate_ack(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-4")
    svc = service(db, api_settings)
    command = await svc.create(
        users["alice"],
        DeviceCommandCreate(
            device_id=device["id"],
            tool_id="device.alarm.create",
            payload={"time": "08:00"},
            idempotency_key="cmd-ack",
        ),
    )
    acked = await svc.acknowledge(
        users["alice"],
        command.id,
        device["id"],
        DeviceAckRequest(result={"alarm_id": "os-1"}),
    )
    assert acked.status == "acked"
    assert acked.acked_at is not None

    with pytest.raises(Exception) as exc:
        await svc.acknowledge(
            users["alice"],
            command.id,
            device["id"],
            DeviceAckRequest(result={"alarm_id": "os-1"}),
        )
    assert getattr(exc.value, "status_code", None) == 409


async def test_invalid_ack_wrong_device(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-5")
    other = await create_device(db, users["alice"], "Tablet", "fcm-device-6")
    svc = service(db, api_settings)
    command = await svc.create(
        users["alice"],
        DeviceCommandCreate(
            device_id=device["id"],
            tool_id="device.alarm.create",
            payload={"time": "08:00"},
            idempotency_key="cmd-wrong-device",
        ),
    )
    with pytest.raises(Exception) as exc:
        await svc.acknowledge(
            users["alice"],
            command.id,
            other["id"],
            DeviceAckRequest(result={"alarm_id": "os-1"}),
        )
    assert getattr(exc.value, "status_code", None) == 409


async def test_expiry_blocks_ack(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-7")
    svc = service(db, api_settings)
    command = await svc.create(
        users["alice"],
        DeviceCommandCreate(
            device_id=device["id"],
            tool_id="device.reminder.create",
            payload={"title": "x"},
            idempotency_key="cmd-expired",
            ttl_seconds=30,
        ),
    )
    async with db.connection() as conn:
        await conn.execute(
            """
            update public.device_commands
               set expires_at = now() - interval '1 second'
             where id = $1
            """,
            command.id,
        )
    with pytest.raises(Exception) as exc:
        await svc.acknowledge(
            users["alice"],
            command.id,
            device["id"],
            DeviceAckRequest(result={"ok": True}),
        )
    assert getattr(exc.value, "status_code", None) == 409


async def test_idempotent_creation(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-8")
    svc = service(db, api_settings)
    payload = DeviceCommandCreate(
        device_id=device["id"],
        tool_id="device.timer.create",
        payload={"seconds": 5},
        idempotency_key="same-key",
    )
    first = await svc.create(users["alice"], payload)
    second = await svc.create(users["alice"], payload)
    assert first.id == second.id
    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.device_commands") == 1


async def test_unsupported_tool_rejected(db, users, api_settings):
    device = await create_device(db, users["alice"], "Pixel", "fcm-device-9")
    svc = service(db, api_settings)
    with pytest.raises(Exception) as exc:
        await svc.create(
            users["alice"],
            DeviceCommandCreate(
                device_id=device["id"],
                tool_id="shell.exec",
                payload={},
                idempotency_key="cmd-shell",
            ),
        )
    assert getattr(exc.value, "status_code", None) == 422
