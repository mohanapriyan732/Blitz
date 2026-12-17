"""Shared pytest fixtures: real RSA keys and signed JWTs (no security mocks)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.config import Settings, get_settings

TEST_SUPABASE_URL = "https://test.supabase.co"
TEST_ISSUER = f"{TEST_SUPABASE_URL}/auth/v1"
TEST_JWKS_URL = f"{TEST_ISSUER}/.well-known/jwks.json"


@pytest.fixture(scope="session")
def rsa_private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def rsa_public_key(rsa_private_key):
    return rsa_private_key.public_key()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        environment="test",
        supabase_url=TEST_SUPABASE_URL,
        supabase_jwks_url=TEST_JWKS_URL,
        jwt_audience="authenticated",
        jwt_issuer=TEST_ISSUER,
    )


@pytest.fixture
def fake_jwks(monkeypatch, rsa_public_key):
    """Replace only the key source; real signature verification still runs."""

    class FakeJwksClient:
        def get_signing_key_from_jwt(self, token: str):
            return SimpleNamespace(key=rsa_public_key, algorithm_name="RS256")

    monkeypatch.setattr("app.auth._jwks_client", lambda url: FakeJwksClient())


@pytest.fixture
def make_token(rsa_private_key) -> Callable[..., str]:
    def _make(
        *,
        sub: str | None = str(uuid.uuid4()),
        aud: str = "authenticated",
        iss: str = TEST_ISSUER,
        expires_in: timedelta = timedelta(minutes=5),
        algorithm: str = "RS256",
        kid: str = "test-key",
        signing_key=None,
        extra_claims: dict | None = None,
    ) -> str:
        now = datetime.now(UTC)
        payload = {
            "sub": sub,
            "aud": aud,
            "iss": iss,
            "iat": now,
            "exp": now + expires_in,
            "role": "authenticated",
            "email": "alice@example.com",
            **(extra_claims or {}),
        }
        if sub is None:
            payload.pop("sub")
        key = None if algorithm == "none" else (signing_key or rsa_private_key)
        return jwt.encode(payload, key, algorithm=algorithm, headers={"kid": kid})

    return _make


@pytest.fixture
def client(settings):
    from app.main import app

    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
