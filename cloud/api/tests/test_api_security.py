"""Security-focused API tests.

Covers authentication failures, cross-user access attempts, rate limiting,
body limits, database outages, log hygiene and the error envelope.
"""

import logging
import uuid
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
from asgi_lifespan import LifespanManager

from app.main import create_app
from app.rate_limit import InMemoryFixedWindowRateLimiter


@pytest.mark.parametrize("path", ["/v1/me", "/v1/devices", "/v1/conversations", "/v1/memories"])
async def test_protected_reads_require_auth(client, path):
    response = await client.get(path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_protected_writes_require_auth(client):
    assert (await client.post("/v1/conversations", json={"title": "x"})).status_code == 401
    assert (
        await client.post("/v1/memories", json={"kind": "fact", "content": "x"})
    ).status_code == 401
    assert (await client.delete(f"/v1/devices/{uuid.uuid4()}")).status_code == 401


async def test_expired_token_rejected_at_endpoint(client, users, make_token, fake_jwks):
    token = make_token(sub=str(users["alice"]), expires_in=timedelta(minutes=-5))
    response = await client.get("/v1/devices", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_wrong_audience_rejected_at_endpoint(client, users, make_token, fake_jwks):
    token = make_token(sub=str(users["alice"]), aud="service_role")
    response = await client.get("/v1/devices", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_two_user_isolation_across_resources(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])

    conversation = (
        await client.post("/v1/conversations", headers=alice, json={"title": "A"})
    ).json()
    memory = (
        await client.post("/v1/memories", headers=alice, json={"kind": "fact", "content": "A only"})
    ).json()
    device = (
        await client.post("/v1/devices", headers=alice, json={"device_name": "A phone"})
    ).json()

    # Bob cannot read or mutate anything of Alice's, and receives 404 (not 403),
    # which does not confirm the resource exists.
    assert (
        await client.get(f"/v1/conversations/{conversation['id']}", headers=bob)
    ).status_code == 404
    assert (
        await client.delete(f"/v1/conversations/{conversation['id']}", headers=bob)
    ).status_code == 404
    assert (
        await client.get(f"/v1/conversations/{conversation['id']}/messages", headers=bob)
    ).status_code == 404
    assert (
        await client.post(
            f"/v1/conversations/{conversation['id']}/messages",
            headers=bob,
            json={"content": "intrusion"},
        )
    ).status_code == 404
    assert (await client.delete(f"/v1/memories/{memory['id']}", headers=bob)).status_code == 404
    assert (await client.delete(f"/v1/devices/{device['id']}", headers=bob)).status_code == 404

    assert (await client.get("/v1/conversations", headers=bob)).json()["items"] == []
    assert (await client.get("/v1/memories", headers=bob)).json()["items"] == []
    assert (await client.get("/v1/devices", headers=bob)).json()["items"] == []


async def test_user_id_in_body_is_rejected(client, users, auth_headers, fake_jwks):
    response = await client.post(
        "/v1/conversations",
        headers=auth_headers(users["alice"]),
        json={"title": "x", "user_id": str(users["bob"])},
    )
    assert response.status_code == 422


async def test_rate_limit(api_settings, users, auth_headers, fake_jwks):
    limited_app = create_app(
        settings=api_settings, rate_limiter=InMemoryFixedWindowRateLimiter(limit=2)
    )
    async with LifespanManager(limited_app):
        transport = httpx.ASGITransport(app=limited_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            headers = auth_headers(users["alice"])
            assert (await http.get("/v1/devices", headers=headers)).status_code == 200
            assert (await http.get("/v1/devices", headers=headers)).status_code == 200
            response = await http.get("/v1/devices", headers=headers)
            assert response.status_code == 429
            assert response.json()["error"]["code"] == "RATE_LIMITED"
            assert "retry-after" in response.headers


async def test_body_size_limit(api_settings, users, auth_headers, fake_jwks):
    small = replace(api_settings, max_request_body_bytes=200)
    limited_app = create_app(settings=small)
    async with LifespanManager(limited_app):
        transport = httpx.ASGITransport(app=limited_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            response = await http.post(
                "/v1/memories",
                headers=auth_headers(users["alice"]),
                json={"kind": "fact", "content": "x" * 500},
            )
            assert response.status_code == 413
            assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_database_unavailable_returns_503(settings, auth_headers, fake_jwks):
    dead = replace(
        settings,
        database_url="postgresql://postgres@127.0.0.1:1/postgres",
        db_retry_seconds=0,
        db_acquire_timeout=0.5,
    )
    dead_app = create_app(settings=dead)
    async with LifespanManager(dead_app):
        transport = httpx.ASGITransport(app=dead_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            # Liveness stays up; data endpoints fail closed.
            assert (await http.get("/health")).status_code == 200
            assert (await http.get("/health/database")).status_code == 503

            response = await http.get("/v1/devices", headers=auth_headers(uuid.uuid4()))
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
            assert response.headers["retry-after"] == "5"
            # No connection details in the response.
            assert "127.0.0.1" not in response.text


async def test_request_logging_never_contains_message_content(
    client, users, auth_headers, fake_jwks, caplog
):
    caplog.set_level(logging.INFO, logger="blitz.request")
    headers = auth_headers(users["alice"])
    conversation = (
        await client.post("/v1/conversations", headers=headers, json={"title": "logs"})
    ).json()
    secret = "very-private-message-9f3c"
    response = await client.post(
        f"/v1/conversations/{conversation['id']}/messages",
        headers=headers,
        json={"content": secret},
    )
    assert response.status_code == 201
    assert secret not in caplog.text
    assert "http_request" in caplog.text


async def test_error_envelope_shape(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    not_found = await client.get(f"/v1/conversations/{uuid.uuid4()}", headers=headers)
    assert not_found.status_code == 404
    body = not_found.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == "NOT_FOUND"

    malformed = await client.get("/v1/conversations/not-a-uuid", headers=headers)
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "VALIDATION_ERROR"

    unauthorized = await client.get("/v1/conversations")
    assert unauthorized.status_code == 401
    assert unauthorized.json()["error"]["code"] == "UNAUTHORIZED"
