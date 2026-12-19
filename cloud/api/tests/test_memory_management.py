"""M8 memory management API: CRUD, corrections, archive, preferences, isolation."""

import asyncpg
import pytest

from app.contracts import MemoryCreate, MemoryUpdate
from app.repositories import memories
from app.services.memory import MemoryService


async def create_memory(client, headers, content="likes tea", kind="preference"):
    response = await client.post(
        "/v1/memories", headers=headers, json={"kind": kind, "content": content}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_get_correct_archive_and_permanent_delete(client, db, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    memory = await create_memory(client, headers)

    got = await client.get(f"/v1/memories/{memory['id']}", headers=headers)
    assert got.status_code == 200
    assert got.json()["origin"] == "explicit"
    assert got.json()["source"] == "manual"

    corrected = await client.patch(
        f"/v1/memories/{memory['id']}",
        headers=headers,
        json={"content": "likes green tea", "importance": 5},
    )
    assert corrected.status_code == 200
    body = corrected.json()
    assert body["content"] == "likes green tea"
    assert body["origin"] == "user_corrected"
    assert body["confidence"] == 1.0

    archived = await client.post(f"/v1/memories/{memory['id']}/archive", headers=headers)
    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None
    assert (await client.get("/v1/memories", headers=headers)).json()["items"] == []
    only_archived = (await client.get("/v1/memories?archived=true", headers=headers)).json()
    assert [item["id"] for item in only_archived["items"]] == [memory["id"]]

    deleted = await client.delete(f"/v1/memories/{memory['id']}/permanent", headers=headers)
    assert deleted.status_code == 204
    async with db.connection() as conn:
        assert (
            await conn.fetchval("select count(*) from public.memories where id = $1", memory["id"])
            == 0
        )
    assert (await client.get(f"/v1/memories/{memory['id']}", headers=headers)).status_code == 404


async def test_soft_delete_then_permanent_delete(client, db, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    memory = await create_memory(client, headers, "temporary")
    assert (await client.delete(f"/v1/memories/{memory['id']}", headers=headers)).status_code == 204
    async with db.connection() as conn:
        row = await conn.fetchrow(
            "select deleted_at from public.memories where id = $1", memory["id"]
        )
    assert row["deleted_at"] is not None
    # A soft-deleted memory can still be permanently removed by its owner.
    assert (
        await client.delete(f"/v1/memories/{memory['id']}/permanent", headers=headers)
    ).status_code == 204


async def test_preferences_default_and_toggle(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    initial = await client.get("/v1/memories/preferences", headers=headers)
    assert initial.status_code == 200
    assert initial.json()["auto_extraction"] is True

    updated = await client.patch(
        "/v1/memories/preferences", headers=headers, json={"auto_extraction": False}
    )
    assert updated.status_code == 200
    assert updated.json()["auto_extraction"] is False
    assert (await client.get("/v1/memories/preferences", headers=headers)).json()[
        "auto_extraction"
    ] is False


async def test_clear_all(client, db, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    await create_memory(client, headers, "one")
    await create_memory(client, headers, "two")
    cleared = await client.delete("/v1/memories", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["deleted"] == 2
    assert (await client.get("/v1/memories", headers=headers)).json()["items"] == []
    async with db.connection() as conn:
        assert (
            await conn.fetchval(
                "select count(*) from public.memories where user_id = $1 and deleted_at is null",
                users["alice"],
            )
            == 0
        )


async def test_search_filter_and_kind(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    await create_memory(client, headers, "Alice loves hiking in the mountains", "fact")
    await create_memory(client, headers, "Alice prefers tea", "preference")

    hiking = (await client.get("/v1/memories?q=hiking", headers=headers)).json()
    assert [item["kind"] for item in hiking["items"]] == ["fact"]
    preferences = (await client.get("/v1/memories?kind=preference", headers=headers)).json()
    assert len(preferences["items"]) == 1


async def test_cross_user_access_is_denied(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    memory = await create_memory(client, alice, "Alice private")

    assert (await client.get(f"/v1/memories/{memory['id']}", headers=bob)).status_code == 404
    assert (
        await client.patch(
            f"/v1/memories/{memory['id']}", headers=bob, json={"content": "hijacked"}
        )
    ).status_code == 404
    assert (
        await client.post(f"/v1/memories/{memory['id']}/archive", headers=bob)
    ).status_code == 404
    assert (await client.delete(f"/v1/memories/{memory['id']}", headers=bob)).status_code == 404
    assert (
        await client.delete(f"/v1/memories/{memory['id']}/permanent", headers=bob)
    ).status_code == 404
    # Bob clearing his memories must not affect Alice.
    assert (await client.delete("/v1/memories", headers=bob)).json()["deleted"] == 0
    assert len((await client.get("/v1/memories", headers=alice)).json()["items"]) == 1


async def test_patch_rejects_secrets(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    memory = await create_memory(client, headers)
    response = await client.patch(
        f"/v1/memories/{memory['id']}",
        headers=headers,
        json={"content": "api_key: sk-" + "a" * 20},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("field", ["kind", "content", "importance"])
async def test_patch_rejects_explicit_null(client, users, auth_headers, fake_jwks, field):
    headers = auth_headers(users["alice"])
    memory = await create_memory(client, headers)
    response = await client.patch(
        f"/v1/memories/{memory['id']}", headers=headers, json={field: None}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_whitespace_content_is_rejected(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    created = await client.post(
        "/v1/memories", headers=headers, json={"kind": "fact", "content": "   "}
    )
    assert created.status_code == 422
    memory = await create_memory(client, headers)
    patched = await client.patch(
        f"/v1/memories/{memory['id']}", headers=headers, json={"content": "   "}
    )
    assert patched.status_code == 422


async def test_empty_patch_does_not_mark_corrected(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    memory = await create_memory(client, headers)
    response = await client.patch(f"/v1/memories/{memory['id']}", headers=headers, json={})
    assert response.status_code == 200
    assert response.json()["origin"] == "explicit"
    assert response.json()["confidence"] == 1.0


async def test_body_cannot_override_owner(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    response = await client.post(
        "/v1/memories",
        headers=headers,
        json={"kind": "fact", "content": "x", "user_id": str(users["bob"])},
    )
    assert response.status_code == 422


async def test_service_layer_never_adopts_body_owner(db, users, api_settings):
    """The service takes the owner as an argument; contracts have no user field."""
    assert "user_id" not in MemoryCreate.model_fields
    assert "user_id" not in MemoryUpdate.model_fields
    async with db.connection() as conn:
        created = await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="scoped")
        )
        assert await memories.get(conn, users["bob"], created.id) is None
        assert await memories.get(conn, users["alice"], created.id) is not None


async def test_archived_and_deleted_are_excluded_from_retrieval(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        archived = await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="archived hiking note")
        )
        await memories.archive(conn, users["alice"], archived.id)
        deleted = await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="deleted hiking note")
        )
        await memories.soft_delete(conn, users["alice"], deleted.id)
        active = await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="active hiking note")
        )
        found = await service.retrieve(conn, users["alice"], "hiking", limit=5)
    ids = [memory.id for memory in found]
    assert active.id in ids
    assert archived.id not in ids
    assert deleted.id not in ids


async def test_migration_schema_defaults(db, users):
    async with db.connection() as conn:
        row = await conn.fetchrow(
            """
            insert into public.memories (user_id, kind, content, source)
            values ($1, 'goal', 'ship M8', 'manual')
            returning origin, archived_at, expires_at, review_at
            """,
            users["alice"],
        )
        assert row["origin"] == "explicit"
        assert row["archived_at"] is None
        prefs = await conn.fetchrow(
            """
            insert into public.memory_preferences (user_id)
            values ($1) returning auto_extraction
            """,
            users["alice"],
        )
        assert prefs["auto_extraction"] is True
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                """
                insert into public.memories (user_id, kind, content, source, origin)
                values ($1, 'fact', 'concurrent inference', 'conversation', 'inferred')
                """,
                users["alice"],
            )
            await conn.execute(
                """
                insert into public.memories (user_id, kind, content, source, origin)
                values ($1, 'fact', 'Concurrent inference', 'conversation', 'inferred')
                """,
                users["alice"],
            )
