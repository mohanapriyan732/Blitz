"""Conversation and message API endpoints."""

import uuid

import pytest


async def _create_conversation(client, headers, title="Conversation") -> dict:
    response = await client.post("/v1/conversations", headers=headers, json={"title": title})
    assert response.status_code == 201
    return response.json()


async def test_conversation_lifecycle(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    created = await _create_conversation(client, headers, "Hello")

    fetched = await client.get(f"/v1/conversations/{created['id']}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Hello"

    listed = await client.get("/v1/conversations", headers=headers)
    assert [c["id"] for c in listed.json()["items"]] == [created["id"]]

    deleted = await client.delete(f"/v1/conversations/{created['id']}", headers=headers)
    assert deleted.status_code == 204
    gone = await client.get(f"/v1/conversations/{created['id']}", headers=headers)
    assert gone.status_code == 404


async def test_delete_conversation_cascades_messages(client, db, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    conversation = await _create_conversation(client, headers)
    message = await client.post(
        f"/v1/conversations/{conversation['id']}/messages",
        headers=headers,
        json={"content": "hello"},
    )
    assert message.status_code == 201

    await client.delete(f"/v1/conversations/{conversation['id']}", headers=headers)
    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.messages") == 0


async def test_message_is_persisted_and_touches_conversation(
    client, users, auth_headers, fake_jwks
):
    headers = auth_headers(users["alice"])
    conversation = await _create_conversation(client, headers)

    response = await client.post(
        f"/v1/conversations/{conversation['id']}/messages",
        headers=headers,
        json={"content": "hello BLITZ"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "user"
    assert body["content"] == "hello BLITZ"
    assert body["conversation_id"] == conversation["id"]

    fetched = await client.get(f"/v1/conversations/{conversation['id']}", headers=headers)
    assert fetched.json()["last_message_at"] is not None


async def test_message_creation_is_idempotent(client, db, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    conversation = await _create_conversation(client, headers)
    payload = {"content": "only once", "client_message_id": "client-1"}

    first = await client.post(
        f"/v1/conversations/{conversation['id']}/messages", headers=headers, json=payload
    )
    replay = await client.post(
        f"/v1/conversations/{conversation['id']}/messages", headers=headers, json=payload
    )
    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]

    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.messages") == 1


async def test_message_idempotency_is_per_conversation(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    one = await _create_conversation(client, headers, "one")
    two = await _create_conversation(client, headers, "two")
    payload = {"content": "hi", "client_message_id": "same-id"}

    first = await client.post(
        f"/v1/conversations/{one['id']}/messages", headers=headers, json=payload
    )
    second = await client.post(
        f"/v1/conversations/{two['id']}/messages", headers=headers, json=payload
    )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] != second.json()["id"]


async def test_message_list_pagination(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    conversation = await _create_conversation(client, headers)
    for index in range(3):
        response = await client.post(
            f"/v1/conversations/{conversation['id']}/messages",
            headers=headers,
            json={"content": f"message {index}"},
        )
        assert response.status_code == 201

    first = (
        await client.get(
            f"/v1/conversations/{conversation['id']}/messages?limit=2&offset=0",
            headers=headers,
        )
    ).json()
    second = (
        await client.get(
            f"/v1/conversations/{conversation['id']}/messages?limit=2&offset=2",
            headers=headers,
        )
    ).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    assert len(second["items"]) == 1 and second["has_more"] is False
    # Newest first.
    assert first["items"][0]["content"] == "message 2"


async def test_messages_are_scoped_to_the_conversation_owner(
    client, users, auth_headers, fake_jwks
):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    conversation = await _create_conversation(client, alice)

    assert (
        await client.post(
            f"/v1/conversations/{conversation['id']}/messages",
            headers=bob,
            json={"content": "intrusion"},
        )
    ).status_code == 404
    assert (
        await client.get(f"/v1/conversations/{conversation['id']}/messages", headers=bob)
    ).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"content": ""},
        {"content": "x" * 8001},
        {"content": "hi", "unknown_field": 1},
        {"content": "hi", "client_message_id": ""},
    ],
)
async def test_message_validation(client, users, auth_headers, fake_jwks, payload):
    headers = auth_headers(users["alice"])
    conversation = await _create_conversation(client, headers)
    response = await client.post(
        f"/v1/conversations/{conversation['id']}/messages", headers=headers, json=payload
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_message_to_unknown_conversation(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    response = await client.post(
        f"/v1/conversations/{uuid.uuid4()}/messages",
        headers=headers,
        json={"content": "hi"},
    )
    assert response.status_code == 404


async def test_conversation_pagination(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    for index in range(3):
        await _create_conversation(client, headers, f"conversation {index}")

    first = (await client.get("/v1/conversations?limit=2", headers=headers)).json()
    second = (await client.get("/v1/conversations?limit=2&offset=2", headers=headers)).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    assert len(second["items"]) == 1 and second["has_more"] is False


async def test_malformed_uuid_is_rejected(client, users, auth_headers, fake_jwks):
    response = await client.get(
        "/v1/conversations/not-a-uuid", headers=auth_headers(users["alice"])
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
