"""FCM HTTP v1 transport mapping against a mocked HTTP layer (no real FCM)."""

import json

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.push import FcmCredentials, GoogleFcmTransport


def credentials() -> FcmCredentials:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return FcmCredentials(
        project_id="test-project",
        client_email="svc@test.iam.gserviceaccount.com",
        private_key=pem,
    )


def build(handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GoogleFcmTransport(credentials(), client=client), client


def oauth_ok(request: httpx.Request) -> httpx.Response:
    assert request.url.host == "oauth2.googleapis.com"
    return httpx.Response(200, json={"access_token": "access-token", "expires_in": 3600})


async def test_send_posts_data_only_message():
    captured: list[httpx.Request] = []

    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return oauth_ok(request)
        captured.append(request)
        return httpx.Response(200, json={"name": "projects/test/messages/1"})

    transport, client = build(handler)
    result = await transport.send("device-token", {"v": "1", "notification_id": "n1"})
    assert result.ok
    body = json.loads(captured[0].content)
    assert captured[0].url.path == "/v1/projects/test-project/messages:send"
    assert body["message"]["token"] == "device-token"
    assert body["message"]["data"] == {"v": "1", "notification_id": "n1"}
    assert "notification" not in body["message"]
    await client.aclose()


@pytest.mark.parametrize(
    "response, permanent",
    [
        (
            httpx.Response(
                404,
                json={
                    "error": {
                        "status": "NOT_FOUND",
                        "details": [{"errorCode": "UNREGISTERED"}],
                    }
                },
            ),
            True,
        ),
        (
            httpx.Response(
                400,
                json={
                    "error": {
                        "status": "INVALID_ARGUMENT",
                        "details": [{"errorCode": "INVALID_ARGUMENT"}],
                    }
                },
            ),
            True,
        ),
        (httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}}), False),
        (httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}}), False),
    ],
)
async def test_error_classification(response, permanent):
    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return oauth_ok(request)
        return response

    transport, client = build(handler)
    result = await transport.send("device-token", {})
    assert not result.ok
    assert result.permanent is permanent
    assert "device-token" not in (result.error or "")
    await client.aclose()


async def test_retry_after_is_propagated():
    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return oauth_ok(request)
        return httpx.Response(
            429, json={"error": {"status": "RESOURCE_EXHAUSTED"}}, headers={"Retry-After": "42"}
        )

    transport, client = build(handler)
    result = await transport.send("device-token", {})
    assert result.retry_after_seconds == 42.0
    await client.aclose()


async def test_timeout_is_transient():
    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return oauth_ok(request)
        raise httpx.ConnectTimeout("timed out", request=request)

    transport, client = build(handler)
    result = await transport.send("device-token", {})
    assert not result.ok and not result.permanent
    assert result.error == "fcm timeout"
    await client.aclose()


async def test_network_error_is_transient():
    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return oauth_ok(request)
        raise httpx.ConnectError("no route", request=request)

    transport, client = build(handler)
    result = await transport.send("device-token", {})
    assert not result.ok and not result.permanent
    assert result.error == "fcm network error"
    await client.aclose()


async def test_token_exchange_failure_is_safe():
    def handler(request):
        return httpx.Response(401, json={"error": "invalid_grant"})

    transport, client = build(handler)
    result = await transport.send("device-token", {})
    assert not result.ok
    assert result.error == "fcm authentication failed"
    assert "device-token" not in result.error
    await client.aclose()
