"""Memory API endpoints."""

import pytest


async def test_memory_lifecycle_and_soft_delete(client, db, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    created = await client.post(
        "/v1/memories",
        headers=headers,
        json={"kind": "preference", "content": "likes tea", "importance": 4},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["source"] == "manual"  # server-controlled
    assert body["importance"] == 4

    listed = await client.get("/v1/memories", headers=headers)
    assert [m["id"] for m in listed.json()["items"]] == [body["id"]]

    deleted = await client.delete(f"/v1/memories/{body['id']}", headers=headers)
    assert deleted.status_code == 204
    assert (await client.get("/v1/memories", headers=headers)).json()["items"] == []

    async with db.connection() as conn:
        row = await conn.fetchrow(
            "select deleted_at from public.memories where id = $1", body["id"]
        )
    assert row["deleted_at"] is not None  # soft delete, not removal

    again = await client.delete(f"/v1/memories/{body['id']}", headers=headers)
    assert again.status_code == 404


async def test_memory_kind_filter_and_pagination(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    for kind in ("fact", "fact", "preference"):
        response = await client.post(
            "/v1/memories", headers=headers, json={"kind": kind, "content": f"a {kind}"}
        )
        assert response.status_code == 201

    facts = (await client.get("/v1/memories?kind=fact", headers=headers)).json()
    assert len(facts["items"]) == 2
    assert all(m["kind"] == "fact" for m in facts["items"])

    first = (await client.get("/v1/memories?limit=2", headers=headers)).json()
    second = (await client.get("/v1/memories?limit=2&offset=2", headers=headers)).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    assert len(second["items"]) == 1 and second["has_more"] is False


async def test_memories_are_user_scoped(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    memory = (
        await client.post(
            "/v1/memories", headers=alice, json={"kind": "fact", "content": "private"}
        )
    ).json()

    assert (await client.get("/v1/memories", headers=bob)).json()["items"] == []
    response = await client.delete(f"/v1/memories/{memory['id']}", headers=bob)
    assert response.status_code == 404
    assert len((await client.get("/v1/memories", headers=alice)).json()["items"]) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "fact", "content": ""},
        {"kind": "secret", "content": "x"},
        {"kind": "fact", "content": "x" * 4001},
        {"kind": "fact", "content": "x", "importance": 6},
        {"kind": "fact", "content": "x", "source": "tool"},
    ],
)
async def test_memory_validation(client, users, auth_headers, fake_jwks, payload):
    response = await client.post("/v1/memories", headers=auth_headers(users["alice"]), json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
