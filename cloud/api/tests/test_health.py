"""HTTP surface tests: health, authenticated identity and cross-user isolation."""

import uuid
from datetime import timedelta


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "blitz-api", "version": "0.1.0"}


def test_me_requires_token(client):
    response = client.get("/v1/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_returns_caller_identity(client, make_token, fake_jwks):
    sub = uuid.uuid4()
    response = client.get(
        "/v1/me", headers={"Authorization": f"Bearer {make_token(sub=str(sub))}"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(sub)
    assert body["role"] == "authenticated"


def test_me_never_returns_another_users_identity(client, make_token, fake_jwks):
    alice, bob = uuid.uuid4(), uuid.uuid4()
    alice_body = client.get(
        "/v1/me", headers={"Authorization": f"Bearer {make_token(sub=str(alice))}"}
    ).json()
    bob_body = client.get(
        "/v1/me", headers={"Authorization": f"Bearer {make_token(sub=str(bob))}"}
    ).json()
    assert alice_body["user_id"] == str(alice)
    assert bob_body["user_id"] == str(bob)
    assert alice_body["user_id"] != bob_body["user_id"]


def test_me_rejects_expired_token(client, make_token, fake_jwks):
    token = make_token(expires_in=timedelta(minutes=-5))
    response = client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_me_rejects_wrong_audience(client, make_token, fake_jwks):
    token = make_token(aud="service_role")
    response = client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
