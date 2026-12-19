"""M16 privacy lifecycle: bounded export without secrets, account deletion."""

import base64
from dataclasses import replace
from datetime import UTC, datetime

from app.contracts import ConversationCreate, MemoryCreate
from app.integrations.crypto import TokenCipher
from app.repositories import conversations, integrations, memories, messages

KEY = base64.b64encode(b"k" * 32).decode()


async def seed(db, user_id, label):
    async with db.transaction() as conn:
        await memories.create(conn, user_id, MemoryCreate(kind="fact", content=f"{label} memory"))
        conversation = await conversations.create(conn, user_id, ConversationCreate())
        for index in range(3):
            await messages.create_user_message(
                conn,
                user_id=user_id,
                conversation_id=conversation.id,
                content=f"{label} message {index}",
                client_message_id=None,
            )
        await conn.execute(
            "insert into public.devices (user_id, device_name, fcm_token) values ($1, $2, $3)",
            user_id,
            f"{label} phone",
            f"{label}-fcm-token",
        )


async def test_export_is_owned_bounded_and_secret_free(
    api_client_factory, api_settings, db, users, auth_headers, fake_jwks
):
    await seed(db, users["alice"], "alice")
    await seed(db, users["bob"], "bob")
    settings = replace(api_settings, privacy_export_max_rows=2)
    async with api_client_factory(settings=settings) as api:
        response = await api.get("/v1/privacy/export", headers=auth_headers(users["alice"]))
    assert response.status_code == 200, response.text
    export = response.json()
    text = str(export)
    assert "alice memory" in text
    assert "bob memory" not in text
    assert "bob message" not in text
    assert "fcm_token" not in text
    assert "alice-fcm-token" not in text
    messages_section = export["sections"]["messages"]
    assert len(messages_section["items"]) == 2
    assert messages_section["truncated"] is True
    assert export["sections"]["devices"]["truncated"] is False


async def test_export_excludes_integration_credentials(
    api_client_factory, api_settings, db, users, auth_headers, fake_jwks
):
    cipher = TokenCipher(KEY)
    async with db.transaction() as conn:
        record = await integrations.upsert(
            conn,
            users["alice"],
            provider="google",
            external_account_id="sub",
            external_email="alice@example.com",
            scopes=["s"],
        )
        await integrations.save_credentials(
            conn,
            users["alice"],
            record.id,
            access_token_enc=cipher.encrypt("access-secret"),
            refresh_token_enc=cipher.encrypt("refresh-secret"),
            token_expires_at=datetime.now(UTC),
            scopes="s",
            token_type="Bearer",
        )
    async with api_client_factory(settings=api_settings) as api:
        export = (await api.get("/v1/privacy/export", headers=auth_headers(users["alice"]))).json()
    text = str(export)
    assert "alice@example.com" in text
    assert "access-secret" not in text
    assert "refresh-secret" not in text
    assert "token" not in str(export["sections"]["integrations"]["items"][0]).lower()


class FakeDeleter:
    def __init__(self, *, fail: bool = False) -> None:
        self.called: list = []
        self.fail = fail

    async def delete_user(self, user_id) -> None:
        if self.fail:
            from app.privacy.account import AccountDeletionError

            raise AccountDeletionError("Account deletion failed")
        self.called.append(user_id)


async def test_account_deletion_revokes_and_calls_gateway(
    api_client_factory, api_settings, db, users, auth_headers, fake_jwks
):
    cipher = TokenCipher(KEY)
    async with db.transaction() as conn:
        record = await integrations.upsert(
            conn,
            users["alice"],
            provider="google",
            external_account_id="sub",
            external_email="alice@example.com",
            scopes=["s"],
        )
        await integrations.save_credentials(
            conn,
            users["alice"],
            record.id,
            access_token_enc=cipher.encrypt("access-secret"),
            refresh_token_enc=None,
            token_expires_at=datetime.now(UTC),
            scopes="s",
            token_type="Bearer",
        )
    deleter = FakeDeleter()
    async with api_client_factory(settings=api_settings, account_deleter=deleter) as api:
        response = await api.request(
            "DELETE",
            "/v1/privacy/account",
            headers=auth_headers(users["alice"]),
            json={"confirm": "DELETE"},
        )
    assert response.status_code == 204, response.text
    assert deleter.called == [users["alice"]]
    async with db.connection() as conn:
        credentials = await conn.fetchval("select count(*) from public.integration_credentials")
        status = await conn.fetchval("select status from public.integrations")
    assert credentials == 0
    assert status == "revoked"


async def test_account_deletion_requires_confirmation_and_configuration(
    client, users, auth_headers, fake_jwks
):
    headers = auth_headers(users["alice"])
    wrong = await client.request(
        "DELETE", "/v1/privacy/account", headers=headers, json={"confirm": "yes"}
    )
    assert wrong.status_code == 422
    unconfigured = await client.request(
        "DELETE", "/v1/privacy/account", headers=headers, json={"confirm": "DELETE"}
    )
    assert unconfigured.status_code == 503


async def test_account_deletion_failure_is_reported(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    async with api_client_factory(
        settings=api_settings, account_deleter=FakeDeleter(fail=True)
    ) as api:
        response = await api.request(
            "DELETE",
            "/v1/privacy/account",
            headers=auth_headers(users["alice"]),
            json={"confirm": "DELETE"},
        )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "PROVIDER_UNAVAILABLE"


async def test_deletion_is_scoped_to_the_caller(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    deleter = FakeDeleter()
    async with api_client_factory(settings=api_settings, account_deleter=deleter) as api:
        response = await api.request(
            "DELETE",
            "/v1/privacy/account",
            headers=auth_headers(users["bob"]),
            json={"confirm": "DELETE"},
        )
    assert response.status_code == 204
    assert deleter.called == [users["bob"]]
