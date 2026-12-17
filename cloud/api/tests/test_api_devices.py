"""Device API endpoints."""

import pytest


async def test_register_list_deactivate(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    created = await client.post(
        "/v1/devices",
        headers=headers,
        json={
            "device_name": "Pixel",
            "platform": "android",
            "android_sdk": 34,
            "fcm_token": "tok-1",
            "timezone": "UTC",
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["device_name"] == "Pixel"
    assert body["is_active"] is True
    assert "fcm_token" not in body  # push token is never returned

    listed = await client.get("/v1/devices", headers=headers)
    assert listed.status_code == 200
    assert [device["id"] for device in listed.json()["items"]] == [body["id"]]

    deleted = await client.delete(f"/v1/devices/{body['id']}", headers=headers)
    assert deleted.status_code == 204
    after = await client.get("/v1/devices", headers=headers)
    assert after.json()["items"] == []


async def test_duplicate_fcm_token_conflicts(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    first = await client.post(
        "/v1/devices", headers=alice, json={"device_name": "A", "fcm_token": "shared"}
    )
    assert first.status_code == 201

    response = await client.post(
        "/v1/devices", headers=bob, json={"device_name": "B", "fcm_token": "shared"}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"
    # Constraint details are not leaked.
    assert "shared" not in response.text


async def test_cannot_delete_another_users_device(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    device = (
        await client.post("/v1/devices", headers=alice, json={"device_name": "A phone"})
    ).json()

    response = await client.delete(f"/v1/devices/{device['id']}", headers=bob)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"

    still_there = await client.get("/v1/devices", headers=alice)
    assert [d["id"] for d in still_there.json()["items"]] == [device["id"]]


async def test_delete_unknown_device(client, users, auth_headers, fake_jwks):
    response = await client.delete(
        "/v1/devices/00000000-0000-4000-8000-000000000000",
        headers=auth_headers(users["alice"]),
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"device_name": ""},
        {"device_name": "Phone", "platform": "windows"},
        {"device_name": "Phone", "android_sdk": 5},
        {"device_name": "Phone", "unknown_field": 1},
    ],
)
async def test_device_validation(client, users, auth_headers, fake_jwks, payload):
    response = await client.post("/v1/devices", headers=auth_headers(users["alice"]), json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_device_pagination(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    for index in range(3):
        response = await client.post(
            "/v1/devices",
            headers=headers,
            json={"device_name": f"device {index}", "fcm_token": f"token-{index}"},
        )
        assert response.status_code == 201

    first = (await client.get("/v1/devices?limit=2&offset=0", headers=headers)).json()
    second = (await client.get("/v1/devices?limit=2&offset=2", headers=headers)).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    assert len(second["items"]) == 1 and second["has_more"] is False

    assert (await client.get("/v1/devices?limit=0", headers=headers)).status_code == 422
    assert (await client.get("/v1/devices?limit=101", headers=headers)).status_code == 422
    assert (await client.get("/v1/devices?offset=-1", headers=headers)).status_code == 422
