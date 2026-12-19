"""M9 API surface: push token lifecycle, preferences and the signed push tick."""

from dataclasses import replace

from app.contracts import DeviceCreate
from app.repositories import devices
from tests.push_fakes import FakeFcmTransport
from tests.signed import signed_headers

SECRET = "dispatch-secret"


async def register(client, headers, name="Phone"):
    response = await client.post("/v1/devices", headers=headers, json={"device_name": name})
    assert response.status_code == 201, response.text
    return response.json()


async def token_of(db, device_id):
    async with db.connection() as conn:
        return await conn.fetchval("select fcm_token from public.devices where id = $1", device_id)


async def test_push_token_registration_rotation_and_removal(
    client, db, users, auth_headers, fake_jwks
):
    headers = auth_headers(users["alice"])
    device = await register(client, headers)

    first = await client.put(
        f"/v1/devices/{device['id']}/push-token",
        headers=headers,
        json={"fcm_token": "token-1"},
    )
    assert first.status_code == 204
    assert await token_of(db, device["id"]) == "token-1"

    rotated = await client.put(
        f"/v1/devices/{device['id']}/push-token",
        headers=headers,
        json={"fcm_token": "token-2"},
    )
    assert rotated.status_code == 204
    assert await token_of(db, device["id"]) == "token-2"

    removed = await client.delete(f"/v1/devices/{device['id']}/push-token", headers=headers)
    assert removed.status_code == 204
    assert await token_of(db, device["id"]) is None


async def test_push_token_cannot_be_set_on_another_users_device(
    client, db, users, auth_headers, fake_jwks
):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    device = await register(client, alice)

    response = await client.put(
        f"/v1/devices/{device['id']}/push-token",
        headers=bob,
        json={"fcm_token": "bob-token"},
    )
    assert response.status_code == 404
    assert await token_of(db, device["id"]) is None


async def test_token_takeover_detaches_previous_account(client, db, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    alice_device = await register(client, alice, "Alice phone")
    bob_device = await register(client, bob, "Bob phone")

    await client.put(
        f"/v1/devices/{alice_device['id']}/push-token",
        headers=alice,
        json={"fcm_token": "shared-token"},
    )
    await client.put(
        f"/v1/devices/{bob_device['id']}/push-token",
        headers=bob,
        json={"fcm_token": "shared-token"},
    )

    assert await token_of(db, alice_device["id"]) is None  # no cross-account leakage
    assert await token_of(db, bob_device["id"]) == "shared-token"


async def test_multiple_devices_per_user(client, db, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    first = await register(client, headers, "Phone")
    second = await register(client, headers, "Tablet")
    for device, token in ((first, "token-1"), (second, "token-2")):
        await client.put(
            f"/v1/devices/{device['id']}/push-token",
            headers=headers,
            json={"fcm_token": token},
        )
    async with db.connection() as conn:
        tokens = await conn.fetch(
            "select fcm_token from public.devices where user_id = $1 "
            "and fcm_token is not null order by fcm_token",
            users["alice"],
        )
    assert [row["fcm_token"] for row in tokens] == ["token-1", "token-2"]


async def test_notification_preferences_are_user_scoped(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])

    defaults = (await client.get("/v1/notifications/preferences", headers=alice)).json()
    assert defaults["push_enabled"] is True
    assert defaults["workflow_completed"] is True

    updated = await client.patch(
        "/v1/notifications/preferences",
        headers=alice,
        json={"workflow_completed": False, "push_enabled": False},
    )
    assert updated.status_code == 200
    assert updated.json()["workflow_completed"] is False
    assert updated.json()["push_enabled"] is False

    # Bob's defaults are untouched.
    bobs = (await client.get("/v1/notifications/preferences", headers=bob)).json()
    assert bobs["workflow_completed"] is True and bobs["push_enabled"] is True


async def test_signed_push_tick_delivers(api_client_factory, api_settings, users, db):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    transport = FakeFcmTransport()
    async with api_client_factory(settings=settings, fcm_transport=transport) as api:
        async with db.connection() as conn:
            device = await devices.create(
                conn, users["alice"], DeviceCreate(device_name="Phone", fcm_token="token-a")
            )
            notification_id = await conn.fetchval(
                "insert into public.notifications (user_id, type, title) "
                "values ($1, 'workflow_completed', 'Done') returning id",
                users["alice"],
            )
            await conn.execute(
                "insert into public.notification_deliveries "
                "(notification_id, user_id, device_id) values ($1, $2, $3)",
                notification_id,
                users["alice"],
                device.id,
            )

        unsigned = await api.post("/internal/push/tick", json={})
        assert unsigned.status_code == 401

        response = await api.post(
            "/internal/push/tick",
            headers=signed_headers(SECRET, path="/internal/push/tick"),
            json={},
        )
    assert response.status_code == 200
    assert response.json()["sent"] == 1
    assert transport.sent == ["token-a"]


async def test_push_tick_without_transport_is_signed_but_idle(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        response = await api.post(
            "/internal/push/tick",
            headers=signed_headers(SECRET, path="/internal/push/tick"),
            json={},
        )
    assert response.status_code == 200
    assert response.json() == {
        "claimed": 0,
        "sent": 0,
        "retrying": 0,
        "failed": 0,
        "skipped": 0,
    }
