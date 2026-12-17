"""Tools API: authentication, catalog, execution, permissions and history."""

from app.repositories import tool_permissions
from app.tools.base import ToolPermissionDecision, ToolPermissionTier
from app.tools.registry import ToolRegistry
from tests.fakes import echo_definition, echo_executor


async def test_tool_endpoints_require_auth(client):
    assert (await client.get("/v1/tools")).status_code == 401
    assert (await client.get("/v1/tool-executions")).status_code == 401
    assert (
        await client.post("/v1/tools/system.get_current_time/execute", json={"arguments": {}})
    ).status_code == 401
    assert (
        await client.put(
            "/v1/tools/system.get_current_time/permission",
            json={"decision": "allowed"},
        )
    ).status_code == 401


async def test_catalog_lists_default_tools(client, users, auth_headers, fake_jwks):
    response = await client.get("/v1/tools", headers=auth_headers(users["alice"]))
    assert response.status_code == 200
    tools = {tool["tool_id"]: tool for tool in response.json()}
    assert {
        "system.get_current_time",
        "memory.search",
        "conversation.get_summary",
    } <= set(tools)

    entry = tools["system.get_current_time"]
    assert entry["permission"] == "read_only"
    assert entry["permission_decision"] == "not_granted"
    assert entry["available"] is False
    assert entry["input_schema"]["additionalProperties"] is False
    assert "executor" not in entry


async def test_get_tool_schema(client, users, auth_headers, fake_jwks):
    response = await client.get("/v1/tools/memory.search", headers=auth_headers(users["alice"]))
    assert response.status_code == 200
    body = response.json()
    assert body["input_schema"]["additionalProperties"] is False
    assert "output_schema" in body


async def test_unknown_and_malformed_tool_ids(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    assert (await client.get("/v1/tools/unknown.tool", headers=headers)).status_code == 404
    assert (await client.get("/v1/tools/NotA-Tool", headers=headers)).status_code == 422


async def test_grant_execute_and_history(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    granted = await client.put(
        "/v1/tools/system.get_current_time/permission",
        headers=headers,
        json={"decision": "allowed"},
    )
    assert granted.status_code == 200
    assert granted.json()["decision"] == "allowed"

    info = (await client.get("/v1/tools/system.get_current_time", headers=headers)).json()
    assert info["available"] is True
    assert info["permission_decision"] == "allowed"

    executed = await client.post(
        "/v1/tools/system.get_current_time/execute",
        headers=headers,
        json={"arguments": {}},
    )
    assert executed.status_code == 200
    body = executed.json()
    assert body["status"] == "succeeded"
    assert "utc_time" in body["output"]
    assert body["replayed"] is False

    history = (await client.get("/v1/tool-executions", headers=headers)).json()
    assert len(history["items"]) == 1
    assert history["items"][0]["status"] == "succeeded"
    assert history["items"][0]["argument_hash"]
    assert "result" not in history["items"][0]


async def test_execute_without_permission_is_denied(client, users, auth_headers, fake_jwks):
    response = await client.post(
        "/v1/tools/memory.search/execute",
        headers=auth_headers(users["alice"]),
        json={"arguments": {"query": "tea"}},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PERMISSION_DENIED"


async def test_revoke_blocks_immediately(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    await client.put(
        "/v1/tools/system.get_current_time/permission",
        headers=headers,
        json={"decision": "allowed"},
    )
    revoked = await client.delete("/v1/tools/system.get_current_time/permission", headers=headers)
    assert revoked.status_code == 204

    response = await client.post(
        "/v1/tools/system.get_current_time/execute",
        headers=headers,
        json={"arguments": {}},
    )
    assert response.status_code == 403

    again = await client.delete("/v1/tools/system.get_current_time/permission", headers=headers)
    # Revocation is idempotent for the owner.
    assert again.status_code == 204


async def test_permissions_and_history_are_user_scoped(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])

    await client.put(
        "/v1/tools/system.get_current_time/permission",
        headers=alice,
        json={"decision": "allowed"},
    )
    await client.post(
        "/v1/tools/system.get_current_time/execute",
        headers=alice,
        json={"arguments": {}},
    )

    bob_tool = (await client.get("/v1/tools/system.get_current_time", headers=bob)).json()
    assert bob_tool["permission_decision"] == "not_granted"
    assert bob_tool["available"] is False
    assert (await client.get("/v1/tool-executions", headers=bob)).json()["items"] == []
    # Bob cannot revoke Alice's grant (he has no row).
    assert (
        await client.delete("/v1/tools/system.get_current_time/permission", headers=bob)
    ).status_code == 404

    # Alice's grant is untouched.
    alice_tool = (await client.get("/v1/tools/system.get_current_time", headers=alice)).json()
    assert alice_tool["permission_decision"] == "allowed"


async def test_sensitive_tool_cannot_be_self_granted(
    api_client_factory, users, auth_headers, fake_jwks
):
    registry = ToolRegistry()
    registry.register(
        echo_definition(tool_id="test.sensitive", permission=ToolPermissionTier.SENSITIVE),
        echo_executor,
    )
    async with api_client_factory(tool_registry=registry) as api:
        response = await api.put(
            "/v1/tools/test.sensitive/permission",
            headers=auth_headers(users["alice"]),
            json={"decision": "allowed"},
        )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_disabled_tool_cannot_be_granted_or_executed(
    api_client_factory, users, auth_headers, fake_jwks, db, migrated_dsn
):
    registry = ToolRegistry()
    registry.register(echo_definition(enabled=False), echo_executor)
    async with api_client_factory(tool_registry=registry) as api:
        headers = auth_headers(users["alice"])
        grant = await api.put(
            "/v1/tools/test.echo/permission",
            headers=headers,
            json={"decision": "allowed"},
        )
        assert grant.status_code == 409

    # Even a pre-existing grant cannot execute a disabled tool.
    async with db.connection() as conn:
        await tool_permissions.upsert(
            conn, users["alice"], "test.echo", ToolPermissionDecision.ALLOWED
        )
    async with api_client_factory(tool_registry=registry) as api:
        response = await api.post(
            "/v1/tools/test.echo/execute",
            headers=auth_headers(users["alice"]),
            json={"arguments": {"text": "hi"}},
        )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "TOOL_DISABLED"


async def test_idempotency_header_replays(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    await client.put(
        "/v1/tools/system.get_current_time/permission",
        headers=headers,
        json={"decision": "allowed"},
    )
    request_headers = {**headers, "Idempotency-Key": "same-key"}
    first = await client.post(
        "/v1/tools/system.get_current_time/execute",
        headers=request_headers,
        json={"arguments": {}},
    )
    replay = await client.post(
        "/v1/tools/system.get_current_time/execute",
        headers=request_headers,
        json={"arguments": {}},
    )
    assert first.status_code == 200
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["execution_id"] == first.json()["execution_id"]

    history = (await client.get("/v1/tool-executions", headers=headers)).json()
    assert len(history["items"]) == 1


async def test_invalid_arguments_return_422(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    await client.put(
        "/v1/tools/memory.search/permission",
        headers=headers,
        json={"decision": "allowed"},
    )
    empty = await client.post(
        "/v1/tools/memory.search/execute",
        headers=headers,
        json={"arguments": {"query": ""}},
    )
    extra = await client.post(
        "/v1/tools/memory.search/execute",
        headers=headers,
        json={"arguments": {"query": "tea", "unexpected": 1}},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "INVALID_ARGUMENTS"
    assert extra.status_code == 422


async def test_unknown_tool_execution(client, users, auth_headers, fake_jwks):
    response = await client.post(
        "/v1/tools/unknown.tool/execute",
        headers=auth_headers(users["alice"]),
        json={"arguments": {}},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "UNKNOWN_TOOL"


async def test_history_pagination(client, users, auth_headers, fake_jwks):
    headers = auth_headers(users["alice"])
    await client.put(
        "/v1/tools/system.get_current_time/permission",
        headers=headers,
        json={"decision": "allowed"},
    )
    for _ in range(3):
        assert (
            await client.post(
                "/v1/tools/system.get_current_time/execute",
                headers=headers,
                json={"arguments": {}},
            )
        ).status_code == 200

    first = (await client.get("/v1/tool-executions?limit=2", headers=headers)).json()
    second = (await client.get("/v1/tool-executions?limit=2&offset=2", headers=headers)).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    assert len(second["items"]) == 1 and second["has_more"] is False


async def test_memory_search_tool_is_user_scoped(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    await client.post(
        "/v1/memories", headers=alice, json={"kind": "fact", "content": "Alice likes tea"}
    )
    await client.post(
        "/v1/memories", headers=bob, json={"kind": "fact", "content": "Bob likes tea"}
    )
    for headers in (alice, bob):
        await client.put(
            "/v1/tools/memory.search/permission",
            headers=headers,
            json={"decision": "allowed"},
        )

    alice_result = await client.post(
        "/v1/tools/memory.search/execute",
        headers=alice,
        json={"arguments": {"query": "tea"}},
    )
    bob_result = await client.post(
        "/v1/tools/memory.search/execute",
        headers=bob,
        json={"arguments": {"query": "tea"}},
    )
    alice_items = [item["content"] for item in alice_result.json()["output"]["items"]]
    bob_items = [item["content"] for item in bob_result.json()["output"]["items"]]
    assert alice_items == ["Alice likes tea"]
    assert bob_items == ["Bob likes tea"]


async def test_conversation_summary_tool_is_user_scoped(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    conversation = (
        await client.post("/v1/conversations", headers=alice, json={"title": "Mine"})
    ).json()
    for headers in (alice, bob):
        await client.put(
            "/v1/tools/conversation.get_summary/permission",
            headers=headers,
            json={"decision": "allowed"},
        )

    own = await client.post(
        "/v1/tools/conversation.get_summary/execute",
        headers=alice,
        json={"arguments": {"conversation_id": conversation["id"]}},
    )
    foreign = await client.post(
        "/v1/tools/conversation.get_summary/execute",
        headers=bob,
        json={"arguments": {"conversation_id": conversation["id"]}},
    )
    assert own.json()["output"]["found"] is True
    assert foreign.json()["output"]["found"] is False
    assert foreign.json()["output"]["title"] is None
