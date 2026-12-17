"""Health and diagnostics endpoints."""

from app import APP_VERSION


async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "blitz-api",
        "version": APP_VERSION,
    }


async def test_database_health(client):
    response = await client.get("/health/database")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "up"
    assert body["latency_ms"] is not None
    # Diagnostics never expose connection details.
    assert "postgresql" not in str(body).lower()
    assert "password" not in str(body).lower()


async def test_me_requires_token(client):
    response = await client.get("/v1/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
