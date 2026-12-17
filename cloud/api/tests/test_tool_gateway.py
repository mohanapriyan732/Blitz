"""Tool gateway against real PostgreSQL.

Covers the security lifecycle: validation, permissions, availability,
approval, rate limits, idempotency, timeouts, durable records and append-only
audit.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import asyncpg
import pytest

from app.contracts import ConversationCreate, MemoryCreate
from app.repositories import (
    conversations,
    memories,
    messages,
    tool_execution_records,
    tool_permissions,
)
from app.tools.base import (
    IdempotencyMode,
    ToolExecutionFailure,
    ToolFailureCategory,
    ToolPermissionDecision,
    ToolPermissionTier,
    ToolResult,
)
from app.tools.errors import ToolErrorCode, ToolExecutionError
from app.tools.gateway import ToolGateway
from app.tools.hashing import argument_hash
from app.tools.registry import ToolRegistry
from tests.fakes import (
    EchoOutput,
    OtherOutput,
    echo_definition,
    echo_executor,
)


async def grant(
    db,
    user_id,
    tool_id: str,
    decision: ToolPermissionDecision = ToolPermissionDecision.ALLOWED,
    *,
    expires_at=None,
) -> None:
    async with db.connection() as conn:
        await tool_permissions.upsert(conn, user_id, tool_id, decision, expires_at=expires_at)


def gateway_for(db, settings, *pairs) -> ToolGateway:
    registry = ToolRegistry()
    for definition, executor in pairs:
        registry.register(definition, executor)
    return ToolGateway(registry=registry, db=db, settings=settings)


async def count_records(db) -> int:
    async with db.connection() as conn:
        return await conn.fetchval("select count(*) from public.tool_execution_records")


async def latest_record(db) -> asyncpg.Record:
    async with db.connection() as conn:
        return await conn.fetchrow(
            "select * from public.tool_execution_records order by created_at desc limit 1"
        )


# ---------------------------------------------------------------------------
# Happy path and durable records
# ---------------------------------------------------------------------------


async def test_executes_allowed_tool_and_records_audit(db, users, api_settings):
    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))

    outcome = await gateway.execute(
        user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hello"}
    )

    assert outcome.output == {"echoed": "hello"}
    assert outcome.replayed is False
    record = await latest_record(db)
    assert record["status"] == "succeeded"
    assert record["permission_decision"] == "allowed"
    assert record["argument_hash"] == argument_hash({"text": "hello"})
    assert record["result"] == {"echoed": "hello"}
    async with db.connection() as conn:
        audit = await conn.fetchrow(
            "select * from public.tool_audit_logs where execution_id = $1",
            outcome.execution_id,
        )
    assert audit["status"] == "succeeded"
    assert audit["result_metadata"] == {"length": 5}


async def test_unknown_tool_rejected_without_records(db, api_settings):
    gateway = gateway_for(db, api_settings)
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(user_id=uuid4(), tool_id="test.nope", raw_arguments={})
    assert exc.value.code is ToolErrorCode.UNKNOWN_TOOL
    assert await count_records(db) == 0


async def test_invalid_arguments_rejected_without_storing_values(db, users, api_settings):
    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))

    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"],
            tool_id="test.echo",
            raw_arguments={"text": "ok", "sneaky": "value-that-must-not-leak"},
        )

    assert exc.value.code is ToolErrorCode.INVALID_ARGUMENTS
    serialized = json.dumps({"message": exc.value.message, "details": exc.value.details})
    assert "value-that-must-not-leak" not in serialized
    assert await count_records(db) == 0


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------


async def test_missing_permission_denies(db, users, api_settings):
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMISSION_DENIED

    record = await latest_record(db)
    assert record["status"] == "denied"
    assert record["permission_decision"] == "not_granted"


async def test_user_denial_blocks(db, users, api_settings):
    await grant(db, users["alice"], "test.echo", ToolPermissionDecision.DENIED)
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMISSION_DENIED


async def test_revoked_permission_blocks_immediately(db, users, api_settings):
    await grant(db, users["alice"], "test.echo")
    async with db.connection() as conn:
        await tool_permissions.revoke(conn, users["alice"], "test.echo")

    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMISSION_DENIED


async def test_expired_permission_blocks(db, users, api_settings):
    await grant(
        db,
        users["alice"],
        "test.echo",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMISSION_DENIED


async def test_another_users_grant_does_not_apply(db, users, api_settings):
    await grant(db, users["bob"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMISSION_DENIED


async def test_disabled_tool_never_executes(db, users, api_settings):
    calls = {"count": 0}

    async def counting(context, arguments):
        calls["count"] += 1
        return await echo_executor(context, arguments)

    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(enabled=False), counting))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.TOOL_DISABLED
    assert calls["count"] == 0
    assert (await latest_record(db))["error_category"] == "TOOL_DISABLED"


async def test_sensitive_tool_requires_approval_and_does_not_run(db, users, api_settings):
    calls = {"count": 0}

    async def counting(context, arguments):
        calls["count"] += 1
        return await echo_executor(context, arguments)

    await grant(db, users["alice"], "test.sensitive")
    gateway = gateway_for(
        db,
        api_settings,
        (
            echo_definition(tool_id="test.sensitive", permission=ToolPermissionTier.SENSITIVE),
            counting,
        ),
    )
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"],
            tool_id="test.sensitive",
            raw_arguments={"text": "hi"},
        )
    assert exc.value.code is ToolErrorCode.APPROVAL_REQUIRED
    assert calls["count"] == 0
    record = await latest_record(db)
    assert record["status"] == "approval_required"
    assert record["approval_required"] is True


# ---------------------------------------------------------------------------
# Timeouts, rate limits, idempotency
# ---------------------------------------------------------------------------


async def test_timeout_is_enforced_and_recorded(db, users, api_settings):
    async def slow(context, arguments):
        await asyncio.sleep(1)
        return await echo_executor(context, arguments)

    await grant(db, users["alice"], "test.slow")
    gateway = gateway_for(
        db, api_settings, (echo_definition(tool_id="test.slow", timeout_seconds=0.05), slow)
    )
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.slow", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.TIMEOUT
    record = await latest_record(db)
    assert record["status"] == "timed_out"
    assert record["error_category"] == "TIMEOUT"


async def test_rate_limit_is_enforced_from_durable_records(db, users, api_settings):
    await grant(db, users["alice"], "test.limited")
    gateway = gateway_for(
        db,
        api_settings,
        (echo_definition(tool_id="test.limited", rate_limit_per_minute=1), echo_executor),
    )
    await gateway.execute(
        user_id=users["alice"], tool_id="test.limited", raw_arguments={"text": "one"}
    )
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.limited", raw_arguments={"text": "two"}
        )
    assert exc.value.code is ToolErrorCode.RATE_LIMITED
    assert (await latest_record(db))["status"] == "rate_limited"


async def test_idempotent_replay_returns_stored_result(db, users, api_settings):
    calls = {"count": 0}

    async def counting(context, arguments):
        calls["count"] += 1
        return await echo_executor(context, arguments)

    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), counting))

    first = await gateway.execute(
        user_id=users["alice"],
        tool_id="test.echo",
        raw_arguments={"text": "once"},
        idempotency_key="key-1",
    )
    replay = await gateway.execute(
        user_id=users["alice"],
        tool_id="test.echo",
        raw_arguments={"text": "once"},
        idempotency_key="key-1",
    )

    assert calls["count"] == 1
    assert replay.replayed is True
    assert replay.execution_id == first.execution_id
    assert replay.output == first.output
    assert await count_records(db) == 1


async def test_idempotency_key_required_when_declared(db, users, api_settings):
    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(
        db,
        api_settings,
        (echo_definition(idempotency=IdempotencyMode.REQUIRED), echo_executor),
    )
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.IDEMPOTENCY_KEY_REQUIRED


async def test_running_replay_is_ambiguous_not_reexecuted(db, users, api_settings):
    async with db.connection() as conn:
        await tool_execution_records.create(
            conn,
            user_id=users["alice"],
            request_id=uuid4(),
            tool_id="test.echo",
            tool_version="1.0.0",
            idempotency_key="busy",
            argument_hash=argument_hash({"text": "hi"}),
            permission_decision="allowed",
            approval_required=False,
            status="running",
            started_at=datetime.now(UTC),
        )
    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))

    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"],
            tool_id="test.echo",
            raw_arguments={"text": "hi"},
            idempotency_key="busy",
        )
    assert exc.value.code is ToolErrorCode.AMBIGUOUS_OUTCOME


async def test_failed_idempotent_attempt_conflicts_on_retry(db, users, api_settings):
    async def failing(context, arguments):
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "Echo failed safely")

    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), failing))

    with pytest.raises(ToolExecutionError) as first:
        await gateway.execute(
            user_id=users["alice"],
            tool_id="test.echo",
            raw_arguments={"text": "hi"},
            idempotency_key="fail-key",
        )
    assert first.value.code is ToolErrorCode.PERMANENT_FAILURE

    with pytest.raises(ToolExecutionError) as retry:
        await gateway.execute(
            user_id=users["alice"],
            tool_id="test.echo",
            raw_arguments={"text": "hi"},
            idempotency_key="fail-key",
        )
    assert retry.value.code is ToolErrorCode.IDEMPOTENCY_CONFLICT


# ---------------------------------------------------------------------------
# Failures and secret handling
# ---------------------------------------------------------------------------


async def test_executor_failure_is_normalized(db, users, api_settings):
    async def failing(context, arguments):
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "The echo service is unavailable")

    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), failing))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMANENT_FAILURE
    assert exc.value.message == "The echo service is unavailable"
    assert (await latest_record(db))["status"] == "failed"


async def test_executor_crash_does_not_leak_details(db, users, api_settings):
    async def crashing(context, arguments):
        raise ValueError("internal-secret-detail")

    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), crashing))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMANENT_FAILURE
    assert "internal-secret-detail" not in str(exc.value)
    assert (await latest_record(db))["status"] == "failed"


async def test_invalid_output_is_rejected(db, users, api_settings):
    async def wrong_output(context, arguments):
        return ToolResult(output=OtherOutput(value="not the declared schema"))

    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), wrong_output))
    with pytest.raises(ToolExecutionError) as exc:
        await gateway.execute(
            user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"}
        )
    assert exc.value.code is ToolErrorCode.PERMANENT_FAILURE
    assert (await latest_record(db))["status"] == "failed"


async def test_raw_arguments_are_never_stored(db, users, api_settings):
    secret = "sk-" + "z" * 24

    async def constant_output(context, arguments):
        # Output does not echo the argument, so the only place the secret could
        # leak into is an argument field (which must be hashed, not stored).
        EchoOutput.model_validate({"echoed": "constant"})
        return ToolResult(output=EchoOutput(echoed="constant"), metadata={"fixed": True})

    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), constant_output))
    await gateway.execute(
        user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": secret}
    )

    async with db.connection() as conn:
        records = await conn.fetch(
            "select row_to_json(r)::text as row from public.tool_execution_records r"
        )
        audits = await conn.fetch(
            "select row_to_json(a)::text as row from public.tool_audit_logs a"
        )
    stored = "".join(row["row"] for row in records + audits)
    assert secret not in stored
    assert argument_hash({"text": secret}) in stored


async def test_audit_is_append_only_for_service_role(db, users, api_settings):
    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    await gateway.execute(user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"})

    async with db.connection() as conn:
        await conn.execute("set role service_role")
        try:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute("update public.tool_audit_logs set status = 'failed'")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute("delete from public.tool_audit_logs")
        finally:
            await conn.execute("reset role")


async def test_audit_trigger_blocks_owner_mutation(db, users, api_settings):
    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    await gateway.execute(user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"})

    async with db.connection() as conn:
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("update public.tool_audit_logs set status = 'failed'")
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("delete from public.tool_audit_logs")


async def test_execution_history_is_user_scoped(db, users, api_settings):
    await grant(db, users["alice"], "test.echo")
    gateway = gateway_for(db, api_settings, (echo_definition(), echo_executor))
    await gateway.execute(user_id=users["alice"], tool_id="test.echo", raw_arguments={"text": "hi"})

    async with db.connection() as conn:
        alice, _ = await tool_execution_records.list_page(conn, users["alice"], limit=10, offset=0)
        bob, _ = await tool_execution_records.list_page(conn, users["bob"], limit=10, offset=0)
    assert len(alice) == 1
    assert bob == []


# ---------------------------------------------------------------------------
# The three real demonstration tools
# ---------------------------------------------------------------------------


async def test_real_demo_tools_execute_through_the_gateway(db, users, api_settings):
    from app.tools.catalog import build_default_registry

    gateway = ToolGateway(registry=build_default_registry(), db=db, settings=api_settings)
    for tool_id in (
        "system.get_current_time",
        "memory.search",
        "conversation.get_summary",
    ):
        await grant(db, users["alice"], tool_id)
        await grant(db, users["bob"], tool_id)

    async with db.connection() as conn:
        await memories.create(
            conn, users["alice"], MemoryCreate(kind="fact", content="Alice likes tea")
        )
        await memories.create(
            conn, users["bob"], MemoryCreate(kind="fact", content="Bob likes tea")
        )
        conversation = await conversations.create(
            conn, users["alice"], ConversationCreate(title="Demo conversation")
        )
        await messages.create_user_message(
            conn,
            user_id=users["alice"],
            conversation_id=conversation.id,
            content="hello",
            client_message_id=None,
        )

    time_outcome = await gateway.execute(
        user_id=users["alice"], tool_id="system.get_current_time", raw_arguments={}
    )
    parsed = datetime.fromisoformat(time_outcome.output["utc_time"])
    assert abs((datetime.now(UTC) - parsed).total_seconds()) < 60

    memory_outcome = await gateway.execute(
        user_id=users["alice"],
        tool_id="memory.search",
        raw_arguments={"query": "tea"},
    )
    contents = [item["content"] for item in memory_outcome.output["items"]]
    assert contents == ["Alice likes tea"]
    assert memory_outcome.output["count"] == 1

    summary = await gateway.execute(
        user_id=users["alice"],
        tool_id="conversation.get_summary",
        raw_arguments={"conversation_id": str(conversation.id)},
    )
    assert summary.output["found"] is True
    assert summary.output["message_count"] == 1

    foreign = await gateway.execute(
        user_id=users["bob"],
        tool_id="conversation.get_summary",
        raw_arguments={"conversation_id": str(conversation.id)},
    )
    assert foreign.output["found"] is False
    assert foreign.output["title"] is None
