"""Repository tests against a real PostgreSQL database.

The API connects with a privileged role in production, so these tests verify
the repository-level user scoping - not RLS.
"""

import asyncpg
import pytest

from app.contracts import ConversationCreate, DeviceCreate, MemoryCreate
from app.llm import LLMUsage, ProviderAttempt
from app.repositories import (
    conversations,
    devices,
    memories,
    messages,
    profiles,
    provider_usage,
)


async def test_profile_lookup_is_scoped_to_the_given_user(db, users):
    async with db.connection() as conn:
        alice = await profiles.get_by_user_id(conn, users["alice"])
        bob = await profiles.get_by_user_id(conn, users["bob"])
    assert alice.display_name == "alice"
    assert bob.display_name == "bob"


async def test_devices_are_scoped_and_soft_deleted(db, users):
    async with db.connection() as conn:
        created = await devices.create(
            conn, users["alice"], DeviceCreate(device_name="Pixel", fcm_token="token-a")
        )
        alice_items, alice_more = await devices.list_page(conn, users["alice"], limit=10, offset=0)
        bob_items, _ = await devices.list_page(conn, users["bob"], limit=10, offset=0)
        assert [d.id for d in alice_items] == [created.id]
        assert bob_items == []
        assert alice_more is False

        assert await devices.deactivate(conn, users["bob"], created.id) is False
        assert await devices.deactivate(conn, users["alice"], created.id) is True
        assert await devices.deactivate(conn, users["alice"], created.id) is False

        remaining, _ = await devices.list_page(conn, users["alice"], limit=10, offset=0)
        assert remaining == []
        row = await conn.fetchrow(
            "select is_active, fcm_token from public.devices where id = $1", created.id
        )
        assert row["is_active"] is False
        assert row["fcm_token"] is None


async def test_duplicate_fcm_token_is_rejected_by_the_database(db, users):
    async with db.connection() as conn:
        await devices.create(
            conn, users["alice"], DeviceCreate(device_name="A", fcm_token="shared")
        )
        with pytest.raises(asyncpg.UniqueViolationError):
            await devices.create(
                conn, users["bob"], DeviceCreate(device_name="B", fcm_token="shared")
            )


async def test_conversations_are_scoped(db, users):
    async with db.connection() as conn:
        created = await conversations.create(
            conn, users["alice"], ConversationCreate(title="Planning")
        )
        assert await conversations.get(conn, users["alice"], created.id) is not None
        assert await conversations.get(conn, users["bob"], created.id) is None
        assert await conversations.exists(conn, users["bob"], created.id) is False

        items, _ = await conversations.list_page(conn, users["bob"], limit=10, offset=0)
        assert items == []

        assert await conversations.delete(conn, users["bob"], created.id) is False
        assert await conversations.delete(conn, users["alice"], created.id) is True


async def test_touch_last_message_only_affects_the_owner(db, users):
    async with db.connection() as conn:
        created = await conversations.create(conn, users["alice"], ConversationCreate(title="Chat"))
        await conversations.touch_last_message(conn, users["bob"], created.id, created.created_at)
        untouched = await conversations.get(conn, users["alice"], created.id)
        assert untouched.last_message_at is None

        await conversations.touch_last_message(conn, users["alice"], created.id, created.created_at)
        touched = await conversations.get(conn, users["alice"], created.id)
        assert touched.last_message_at == created.created_at


async def test_message_creation_is_idempotent_per_client_id(db, users):
    async with db.connection() as conn:
        conversation = await conversations.create(conn, users["alice"], ConversationCreate())
        first, created_first = await messages.create_user_message(
            conn,
            user_id=users["alice"],
            conversation_id=conversation.id,
            content="hello",
            client_message_id="client-1",
        )
        replay, created_replay = await messages.create_user_message(
            conn,
            user_id=users["alice"],
            conversation_id=conversation.id,
            content="hello again",
            client_message_id="client-1",
        )
        second, created_second = await messages.create_user_message(
            conn,
            user_id=users["alice"],
            conversation_id=conversation.id,
            content="other",
            client_message_id="client-2",
        )
        count = await conn.fetchval("select count(*) from public.messages")

    assert created_first is True
    assert created_replay is False
    assert replay.id == first.id
    assert replay.content == "hello"  # the original is returned, not overwritten
    assert created_second is True
    assert second.id != first.id
    assert count == 2


async def test_messages_are_scoped_to_the_user(db, users):
    async with db.connection() as conn:
        conversation = await conversations.create(conn, users["alice"], ConversationCreate())
        await messages.create_user_message(
            conn,
            user_id=users["alice"],
            conversation_id=conversation.id,
            content="hello",
            client_message_id=None,
        )
        own, _ = await messages.list_page(conn, users["alice"], conversation.id, limit=10, offset=0)
        other, _ = await messages.list_page(conn, users["bob"], conversation.id, limit=10, offset=0)
    assert len(own) == 1
    assert other == []


async def test_memories_filter_paginate_and_soft_delete(db, users):
    async with db.connection() as conn:
        for index in range(3):
            await memories.create(
                conn,
                users["alice"],
                MemoryCreate(kind="fact", content=f"fact {index}"),
            )
        await memories.create(
            conn, users["alice"], MemoryCreate(kind="preference", content="likes tea")
        )

        first_page, has_more = await memories.list_page(conn, users["alice"], limit=2, offset=0)
        second_page, has_more_2 = await memories.list_page(conn, users["alice"], limit=2, offset=2)
        assert len(first_page) == 2 and has_more is True
        assert len(second_page) == 2 and has_more_2 is False

        facts, _ = await memories.list_page(conn, users["alice"], limit=10, offset=0, kind="fact")
        assert len(facts) == 3

        bob_items, _ = await memories.list_page(conn, users["bob"], limit=10, offset=0)
        assert bob_items == []

        target = facts[0]
        assert await memories.soft_delete(conn, users["bob"], target.id) is False
        assert await memories.soft_delete(conn, users["alice"], target.id) is True
        assert await memories.soft_delete(conn, users["alice"], target.id) is False

        active, _ = await memories.list_page(conn, users["alice"], limit=10, offset=0, kind="fact")
        assert len(active) == 2
        row = await conn.fetchrow("select deleted_at from public.memories where id = $1", target.id)
        assert row["deleted_at"] is not None


async def test_provider_usage_ledger_and_quota_count(db, users):
    async with db.connection() as conn:
        await provider_usage.record_attempts(
            conn,
            users["alice"],
            [
                ProviderAttempt(
                    provider="fake",
                    model="m",
                    status="succeeded",
                    latency_ms=10,
                    usage=LLMUsage(input_tokens=3, output_tokens=2),
                ),
                ProviderAttempt(
                    provider="other",
                    model="m2",
                    status="failed",
                    latency_ms=5,
                    error_code="timeout",
                ),
            ],
        )
        await provider_usage.record_failure(
            conn,
            users["alice"],
            provider="fake",
            model="m",
            task_class="chat",
            error_code="rate_limited",
        )

        assert await provider_usage.count_succeeded_today(conn, users["alice"]) == 1
        assert await provider_usage.count_succeeded_today(conn, users["bob"]) == 0
        succeeded = await conn.fetchrow(
            "select tokens_in, tokens_out from provider_usage where status = 'succeeded'"
        )
        assert succeeded["tokens_in"] == 3
        assert succeeded["tokens_out"] == 2
