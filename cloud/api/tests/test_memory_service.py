"""Memory policy: retrieval, deletion awareness, isolation and capture rules."""

import pytest
from pydantic import ValidationError

from app.agents.chief import MemoryCandidate
from app.contracts import ConversationCreate, MemoryCreate
from app.repositories import conversations, memories, messages
from app.services.memory import MemoryRejected, MemoryService, contains_secret


@pytest.mark.parametrize(
    "content",
    [
        "password: hunter2",
        "api_key = abc123",
        "my key is sk-" + "a" * 20,
        "Authorization: Bearer " + "x" * 25,
        "-----BEGIN RSA PRIVATE KEY-----",
        "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop",
    ],
)
def test_contains_secret_true(content):
    assert contains_secret(content)


@pytest.mark.parametrize(
    "content",
    ["I prefer tea", "Favorite color is blue", "Remind me to call mom on Friday"],
)
def test_contains_secret_false(content):
    assert not contains_secret(content)


def test_candidate_validation(api_settings):
    service = MemoryService(api_settings)

    valid = service.validate_candidate(
        MemoryCandidate(kind="preference", content="  likes tea  ", importance=4)
    )
    assert valid is not None and valid.content == "likes tea"

    assert (
        service.validate_candidate(
            MemoryCandidate(kind="fact", content="api_key: sk-" + "a" * 20, importance=4)
        )
        is None
    )
    assert (
        service.validate_candidate(
            MemoryCandidate(kind="fact", content="low importance", importance=2)
        )
        is None
    )
    # The contract itself already caps content at 500 chars.
    with pytest.raises(ValidationError):
        MemoryCandidate(kind="fact", content="x" * 600, importance=4)


async def test_retrieve_ranks_excludes_deleted_and_other_users(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        await memories.create(
            conn,
            users["alice"],
            MemoryCreate(kind="preference", content="Alice prefers tea over coffee"),
        )
        await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="Alice works at Acme")
        )
        deleted = await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="tea is deleted")
        )
        await conn.execute(
            "update public.memories set deleted_at = now() where id = $1", deleted.id
        )
        await memories.create(
            conn, users["bob"], MemoryCreate(kind="fact", content="Bob drinks tea")
        )

        found = await service.retrieve(conn, users["alice"], "what about tea?", limit=5)

    contents = [memory.content for memory in found]
    assert any("Alice prefers tea" in content for content in contents)
    assert all("Bob" not in content for content in contents)
    assert all("deleted" not in content for content in contents)


async def test_remember_from_conversation_persists_once(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        conversation = await conversations.create(conn, users["alice"], ConversationCreate())
        user_message, _ = await messages.create_user_message(
            conn,
            user_id=users["alice"],
            conversation_id=conversation.id,
            content="I prefer dark mode",
            client_message_id=None,
        )
        candidate = MemoryCandidate(kind="preference", content="prefers dark mode", importance=4)
        created = await service.remember_from_conversation(
            conn, users["alice"], user_message.id, candidate
        )
        duplicate = await service.remember_from_conversation(
            conn, users["alice"], user_message.id, candidate
        )
        secret = await service.remember_from_conversation(
            conn,
            users["alice"],
            user_message.id,
            MemoryCandidate(kind="fact", content="password: hunter2", importance=4),
        )
        row = await conn.fetchrow(
            "select source, source_message_id from public.memories where id = $1",
            created.id,
        )
        count = await conn.fetchval("select count(*) from public.memories")

    assert created is not None
    assert duplicate is None
    assert secret is None
    assert row["source"] == "conversation"
    assert row["source_message_id"] == user_message.id
    assert count == 1


async def test_create_manual_rejects_secrets(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        with pytest.raises(MemoryRejected):
            await service.create_manual(
                conn,
                users["alice"],
                MemoryCreate(kind="fact", content="api_key: sk-" + "a" * 20),
            )
        created = await service.create_manual(
            conn,
            users["alice"],
            MemoryCreate(kind="fact", content="  harmless fact  "),
        )
    assert created.content == "harmless fact"
