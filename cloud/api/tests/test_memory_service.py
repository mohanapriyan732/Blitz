"""Memory policy: retrieval, deletion awareness, isolation and capture rules."""

import asyncio

import pytest
from pydantic import ValidationError

from app.agents.chief import MemoryCandidate
from app.contracts import ConversationCreate, MemoryCreate, MemoryUpdate
from app.repositories import conversations, memories, messages
from app.services.memory import (
    MemoryRejected,
    MemoryService,
    contains_highly_sensitive,
    contains_secret,
)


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


# ---------------------------------------------------------------------------
# M8 extraction policy
# ---------------------------------------------------------------------------


async def source_message(conn, user_id, content="hello"):
    conversation = await conversations.create(conn, user_id, ConversationCreate())
    message, _ = await messages.create_user_message(
        conn,
        user_id=user_id,
        conversation_id=conversation.id,
        content=content,
        client_message_id=None,
    )
    return message


@pytest.mark.parametrize(
    "content",
    [
        "my ssn is 123-45-6789",
        "card number 4111 1111 1111 1111",
        "I was diagnosed with cancer",
        "I am gay",
        "I follow the Muslim religion",
    ],
)
def test_highly_sensitive_content_is_detected(api_settings, content):
    assert contains_highly_sensitive(content)
    assert (
        MemoryService(api_settings).validate_candidate(
            MemoryCandidate(kind="fact", content=content, importance=4)
        )
        is None
    )


def test_ordinary_content_is_not_sensitive():
    assert not contains_highly_sensitive("Prefers dark mode and tea")
    assert not contains_highly_sensitive("Works at Acme on weekdays")


async def test_extraction_respects_disabled_preference(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        message = await source_message(conn, users["alice"])
        await memories.update_preferences(conn, users["alice"], auto_extraction=False)
        result = await service.remember_from_conversation(
            conn,
            users["alice"],
            message.id,
            MemoryCandidate(kind="preference", content="prefers jazz", importance=4),
        )
    assert result is None


async def test_extraction_skips_near_duplicate(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        await service.create_manual(
            conn, users["alice"], MemoryCreate(kind="preference", content="prefers dark mode")
        )
        message = await source_message(conn, users["alice"])
        result = await service.remember_from_conversation(
            conn,
            users["alice"],
            message.id,
            MemoryCandidate(kind="preference", content="prefers dark mode theme", importance=4),
        )
    assert result is None


async def test_inferred_does_not_shadow_explicit(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        await service.create_manual(
            conn, users["alice"], MemoryCreate(kind="preference", content="prefers dark mode")
        )
        message = await source_message(conn, users["alice"])
        result = await service.remember_from_conversation(
            conn,
            users["alice"],
            message.id,
            MemoryCandidate(kind="preference", content="prefers light mode", importance=4),
        )
    assert result is None


async def test_user_correction_wins_over_inference(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        original = await service.create_manual(
            conn, users["alice"], MemoryCreate(kind="fact", content="lives in Berlin")
        )
        corrected = await service.update(
            conn, users["alice"], original.id, MemoryUpdate(content="lives in Munich")
        )
        message = await source_message(conn, users["alice"])
        inferred = await service.remember_from_conversation(
            conn,
            users["alice"],
            message.id,
            MemoryCandidate(kind="fact", content="lives in Berlin", importance=4),
        )
    assert corrected is not None
    assert corrected.origin == "user_corrected"
    assert inferred is None


async def test_concurrent_extraction_inserts_once(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        message = await source_message(conn, users["alice"])
    candidate = MemoryCandidate(
        kind="preference", content="prefers minimal interfaces", importance=4
    )

    async def attempt():
        async with db.connection() as conn:
            return await service.remember_from_conversation(
                conn, users["alice"], message.id, candidate
            )

    results = await asyncio.gather(attempt(), attempt())
    assert len([result for result in results if result is not None]) == 1
    async with db.connection() as conn:
        count = await conn.fetchval(
            "select count(*) from public.memories where user_id = $1", users["alice"]
        )
    assert count == 1


async def test_retrieve_dedupes_and_updates_last_accessed(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        for kind in ("fact", "preference"):
            await conn.execute(
                """
                insert into public.memories (user_id, kind, content, source)
                values ($1, $2, 'hiking in the mountains', 'manual')
                """,
                users["alice"],
                kind,
            )
        found = await service.retrieve(conn, users["alice"], "hiking", limit=5)
        accessed = await conn.fetchval(
            "select count(*) from public.memories where user_id = $1 "
            "and last_accessed_at is not null",
            users["alice"],
        )
    assert len(found) == 1
    assert accessed >= 1


async def test_archived_memory_is_not_retrieved(db, users, api_settings):
    service = MemoryService(api_settings)
    async with db.connection() as conn:
        created = await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="hiking archive")
        )
        await memories.archive(conn, users["alice"], created.id)
        found = await service.retrieve(conn, users["alice"], "hiking", limit=5)
    assert found == []
