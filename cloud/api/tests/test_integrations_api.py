"""Google integration connection API: OAuth state, encryption, ownership."""

import base64
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from app.integrations.crypto import TokenCipher
from app.integrations.oauth import OAuthAccount, OAuthTokens

KEY = base64.b64encode(b"k" * 32).decode()

SETTINGS = dict(
    google_oauth_client_id="client-id",
    google_oauth_client_secret="client-secret",
    google_oauth_redirect_uri="http://testserver/v1/integrations/google/callback",
    integration_token_key=KEY,
)


class FakeOAuthProvider:
    name = "google"

    def __init__(self) -> None:
        self.refreshed: list[str] = []
        self.revoked: list[str] = []

    async def authorization_url(self, *, state, redirect_uri, scopes):
        return f"https://fake.google/auth?state={state}&scope={' '.join(scopes)}"

    async def exchange_code(self, *, code, redirect_uri):
        return OAuthTokens(
            access_token=f"access-{code}",
            refresh_token="refresh-1",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            scopes=["scope-a"],
        )

    async def refresh(self, refresh_token):
        self.refreshed.append(refresh_token)
        return OAuthTokens(
            access_token="access-refreshed",
            refresh_token="refresh-2",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            scopes=["scope-a"],
        )

    async def revoke(self, token):
        self.revoked.append(token)

    async def account(self, access_token):
        return OAuthAccount(subject="google-sub-1", email="alice@example.com")


async def authorize(api, headers) -> str:
    response = await api.post("/v1/integrations/google/authorize", headers=headers)
    assert response.status_code == 200, response.text
    url = response.json()["authorization_url"]
    return parse_qs(urlparse(url).query)["state"][0]


async def test_authorize_unavailable_without_configuration(client, users, auth_headers, fake_jwks):
    response = await client.post(
        "/v1/integrations/google/authorize", headers=auth_headers(users["alice"])
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


async def test_authorize_callback_connect_and_list(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    async with api_client_factory(settings=settings, integration_provider=provider) as api:
        headers = auth_headers(users["alice"])
        state = await authorize(api, headers)
        callback = await api.get(f"/v1/integrations/google/callback?state={state}&code=abc")
        assert callback.status_code == 200, callback.text
        assert "Google connected" in callback.text

        listed = (await api.get("/v1/integrations", headers=headers)).json()
        assert len(listed) == 1
        assert listed[0]["provider"] == "google"
        assert listed[0]["external_email"] == "alice@example.com"
        assert listed[0]["status"] == "active"

        # The state is single-use.
        replay = await api.get(f"/v1/integrations/google/callback?state={state}&code=abc")
        assert replay.status_code == 400


async def test_tokens_are_encrypted_at_rest(
    api_client_factory, api_settings, users, db, auth_headers, fake_jwks
):
    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    async with api_client_factory(settings=settings, integration_provider=provider) as api:
        headers = auth_headers(users["alice"])
        state = await authorize(api, headers)
        await api.get(f"/v1/integrations/google/callback?state={state}&code=abc")

    async with db.connection() as conn:
        row = await conn.fetchrow(
            "select access_token_enc, refresh_token_enc from public.integration_credentials"
        )
    assert b"refresh-1" not in bytes(row["refresh_token_enc"])
    assert b"access-abc" not in bytes(row["access_token_enc"])
    cipher = TokenCipher(KEY)
    assert cipher.decrypt(row["refresh_token_enc"]) == "refresh-1"
    assert cipher.decrypt(row["access_token_enc"]) == "access-abc"


async def test_cross_user_isolation(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    async with api_client_factory(settings=settings, integration_provider=provider) as api:
        alice = auth_headers(users["alice"])
        bob = auth_headers(users["bob"])
        state = await authorize(api, alice)
        await api.get(f"/v1/integrations/google/callback?state={state}&code=abc")
        integration_id = (await api.get("/v1/integrations", headers=alice)).json()[0]["id"]

        assert (await api.get("/v1/integrations", headers=bob)).json() == []
        assert (
            await api.delete(f"/v1/integrations/{integration_id}", headers=bob)
        ).status_code == 404
        assert len((await api.get("/v1/integrations", headers=alice)).json()) == 1


async def test_disconnect_revokes_and_removes_credentials(
    api_client_factory, api_settings, users, db, auth_headers, fake_jwks
):
    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    async with api_client_factory(settings=settings, integration_provider=provider) as api:
        headers = auth_headers(users["alice"])
        state = await authorize(api, headers)
        await api.get(f"/v1/integrations/google/callback?state={state}&code=abc")
        integration_id = (await api.get("/v1/integrations", headers=headers)).json()[0]["id"]

        assert (
            await api.delete(f"/v1/integrations/{integration_id}", headers=headers)
        ).status_code == 204
        assert (await api.get("/v1/integrations", headers=headers)).json() == []

    assert provider.revoked == ["refresh-1"]
    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.integration_credentials") == 0
        status = await conn.fetchval("select status from public.integrations")
    assert status == "revoked"


async def test_callback_error_consumes_state(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    async with api_client_factory(settings=settings, integration_provider=provider) as api:
        headers = auth_headers(users["alice"])
        state = await authorize(api, headers)
        denied = await api.get(
            f"/v1/integrations/google/callback?state={state}&error=access_denied"
        )
        assert denied.status_code == 400
        retry = await api.get(f"/v1/integrations/google/callback?state={state}&code=abc")
        assert retry.status_code == 400


async def test_callback_rejects_forged_state(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    async with api_client_factory(settings=settings, integration_provider=provider) as api:
        response = await api.get("/v1/integrations/google/callback?state=forged&code=abc")
    assert response.status_code == 400


async def test_state_is_scoped_to_the_user_who_started_it(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    async with api_client_factory(settings=settings, integration_provider=provider) as api:
        alice = auth_headers(users["alice"])
        bob = auth_headers(users["bob"])
        state = await authorize(api, alice)
        await api.get(f"/v1/integrations/google/callback?state={state}&code=abc")
        assert len((await api.get("/v1/integrations", headers=alice)).json()) == 1
        assert (await api.get("/v1/integrations", headers=bob)).json() == []


async def _seed_credentials(db, user_id, *, expires_in_minutes: int, refresh: bool):
    from app.repositories import integrations as integrations_repo

    cipher = TokenCipher(KEY)
    async with db.transaction() as conn:
        record = await integrations_repo.upsert(
            conn,
            user_id,
            provider="google",
            external_account_id="sub",
            external_email="a@example.com",
            scopes=["s"],
        )
        await integrations_repo.save_credentials(
            conn,
            user_id,
            record.id,
            access_token_enc=cipher.encrypt("old-access"),
            refresh_token_enc=cipher.encrypt("refresh-1") if refresh else None,
            token_expires_at=datetime.now(UTC) + timedelta(minutes=expires_in_minutes),
            scopes="s",
            token_type="Bearer",
        )
    return record.id


async def test_access_token_refreshes_outside_the_request(db, users, api_settings):
    from app.integrations.service import IntegrationService
    from app.repositories import integrations as integrations_repo

    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    service = IntegrationService(db, settings, provider=provider)
    integration_id = await _seed_credentials(
        db, users["alice"], expires_in_minutes=-1, refresh=True
    )

    token = await service.access_token(users["alice"])
    assert token == "access-refreshed"
    assert provider.refreshed == ["refresh-1"]
    async with db.connection() as conn:
        credentials = await integrations_repo.get_credentials(conn, users["alice"], integration_id)
    assert TokenCipher(KEY).decrypt(credentials.access_token_enc) == "access-refreshed"
    assert TokenCipher(KEY).decrypt(credentials.refresh_token_enc) == "refresh-2"


async def test_access_token_without_refresh_token_requires_reconnect(db, users, api_settings):
    from app.integrations.oauth import IntegrationNotConnected
    from app.integrations.service import IntegrationService

    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    service = IntegrationService(db, settings, provider=provider)
    await _seed_credentials(db, users["alice"], expires_in_minutes=-1, refresh=False)
    try:
        await service.access_token(users["alice"])
    except IntegrationNotConnected:
        pass
    else:
        raise AssertionError("expected IntegrationNotConnected")


async def test_access_token_valid_does_not_refresh(db, users, api_settings):
    from app.integrations.service import IntegrationService

    provider = FakeOAuthProvider()
    settings = replace(api_settings, **SETTINGS)
    service = IntegrationService(db, settings, provider=provider)
    await _seed_credentials(db, users["alice"], expires_in_minutes=60, refresh=True)
    assert await service.access_token(users["alice"]) == "old-access"
    assert provider.refreshed == []
