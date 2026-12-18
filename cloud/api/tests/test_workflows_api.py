"""Workflow and approval API endpoints (authenticated) + internal worker endpoint."""

import json
from dataclasses import replace

from app.tools.base import ToolPermissionTier
from app.tools.registry import ToolRegistry
from tests.fakes import FakeLLMProvider, echo_definition, echo_executor, make_router
from tests.signed import signed_headers
from tests.workflow_helpers import grant


def plan_json(steps, *, goal="Do it"):
    return json.dumps({"goal": goal, "feasible": True, "explanation": "", "steps": steps})


def raw_step(sequence, tool_id="system.get_current_time", arguments=None):
    return {
        "sequence": sequence,
        "tool_id": tool_id,
        "arguments": arguments or {},
        "depends_on": [],
        "reason": "test",
    }


async def test_workflow_endpoints_require_auth(client):
    assert (await client.get("/v1/workflows")).status_code == 401
    assert (await client.get("/v1/approvals")).status_code == 401
    assert (await client.post("/v1/workflows/plan", json={"instruction": "hi"})).status_code == 401
    assert (await client.post("/internal/worker/tick")).status_code == 401


async def test_internal_worker_requires_secret(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret="worker-secret")
    async with api_client_factory(settings=settings) as api:
        assert (await api.post("/internal/worker/tick")).status_code == 401
        assert (
            await api.post(
                "/internal/worker/tick",
                headers=signed_headers("wrong-secret"),
                json={},
            )
        ).status_code == 401
        assert (
            await api.post(
                "/internal/worker/tick", headers=signed_headers("worker-secret"), json={}
            )
        ).status_code == 200


async def test_end_to_end_plan_start_worker_complete(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    settings = replace(api_settings, dispatch_hmac_secret="worker-secret")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    async with api_client_factory(settings=settings, llm_router=make_router(provider)) as api:
        headers = auth_headers(users["alice"])
        await api.put(
            "/v1/tools/system.get_current_time/permission",
            headers=headers,
            json={"decision": "allowed"},
        )
        planned = await api.post(
            "/v1/workflows/plan", headers=headers, json={"instruction": "what time is it"}
        )
        assert planned.status_code == 200
        plan = planned.json()
        assert plan["feasible"] is True

        created = await api.post(
            "/v1/workflows", headers=headers, json={"title": "Time", "plan": plan}
        )
        assert created.status_code == 201
        workflow_id = created.json()["id"]

        assert (await api.get("/v1/workflows", headers=headers)).json()["items"]
        detail = await api.get(f"/v1/workflows/{workflow_id}", headers=headers)
        assert detail.json()["steps"][0]["tool_id"] == "system.get_current_time"

        started = await api.post(f"/v1/workflows/{workflow_id}/start", headers=headers)
        assert started.status_code == 200
        tick = await api.post(
            "/internal/worker/tick", headers=signed_headers("worker-secret"), json={}
        )
        assert tick.status_code == 200
        assert tick.json()["claimed"] is True
        assert tick.json()["action"] == "workflow_completed"

        final = await api.get(f"/v1/workflows/{workflow_id}", headers=headers)
        assert final.json()["status"] == "completed"
        executions = await api.get(f"/v1/workflows/{workflow_id}/executions", headers=headers)
        assert executions.json()["items"][0]["status"] == "completed"


async def test_pause_resume_cancel(
    api_client_factory, api_settings, users, auth_headers, fake_jwks
):
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    async with api_client_factory(llm_router=make_router(provider)) as api:
        headers = auth_headers(users["alice"])
        await grant_memory_permission(api, headers)
        workflow_id = await create_workflow(api, headers)
        assert (
            await api.post(f"/v1/workflows/{workflow_id}/start", headers=headers)
        ).status_code == 200

        paused = await api.post(f"/v1/workflows/{workflow_id}/pause", headers=headers)
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"
        resumed = await api.post(f"/v1/workflows/{workflow_id}/resume", headers=headers)
        assert resumed.status_code == 200
        assert (
            await api.post(f"/v1/workflows/{workflow_id}/cancel", headers=headers)
        ).status_code == 204
        assert (
            await api.post(f"/v1/workflows/{workflow_id}/start", headers=headers)
        ).status_code == 409


async def test_cross_user_workflow_isolation(api_client_factory, users, auth_headers, fake_jwks):
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    async with api_client_factory(llm_router=make_router(provider)) as api:
        alice = auth_headers(users["alice"])
        bob = auth_headers(users["bob"])
        await grant_memory_permission(api, alice)
        workflow_id = await create_workflow(api, alice)

        assert (await api.get(f"/v1/workflows/{workflow_id}", headers=bob)).status_code == 404
        assert (
            await api.post(f"/v1/workflows/{workflow_id}/start", headers=bob)
        ).status_code == 404
        assert (
            await api.post(f"/v1/workflows/{workflow_id}/cancel", headers=bob)
        ).status_code == 404
        assert (
            await api.get(f"/v1/workflows/{workflow_id}/executions", headers=bob)
        ).status_code == 404
        assert (await api.get("/v1/workflows", headers=bob)).json()["items"] == []


async def test_tampered_plan_is_rejected(api_client_factory, users, auth_headers, fake_jwks):
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    async with api_client_factory(llm_router=make_router(provider)) as api:
        headers = auth_headers(users["alice"])
        await grant_memory_permission(api, headers)
        plan = (
            await api.post("/v1/workflows/plan", headers=headers, json={"instruction": "time"})
        ).json()
        plan["steps"][0]["tool_id"] = "evil.shell"
        response = await api.post(
            "/v1/workflows", headers=headers, json={"title": "Tampered", "plan": plan}
        )
    assert response.status_code == 422


async def test_malformed_workflow_id(api_client_factory, users, auth_headers, fake_jwks):
    async with api_client_factory() as api:
        response = await api.get("/v1/workflows/not-a-uuid", headers=auth_headers(users["alice"]))
    assert response.status_code == 422


async def test_approval_flow_and_cross_user_rejection(
    api_client_factory, api_settings, users, auth_headers, fake_jwks, db
):
    settings = replace(api_settings, dispatch_hmac_secret="worker-secret")
    registry = ToolRegistry()
    registry.register(
        echo_definition(tool_id="test.sensitive", permission=ToolPermissionTier.SENSITIVE),
        echo_executor,
    )
    provider = FakeLLMProvider(script=[plan_json([raw_step(1, "test.sensitive", {"text": "hi"})])])
    async with api_client_factory(
        settings=settings, tool_registry=registry, llm_router=make_router(provider)
    ) as api:
        alice = auth_headers(users["alice"])
        bob = auth_headers(users["bob"])
        await grant(db, users["alice"], "test.sensitive")
        workflow_id = await create_workflow(api, alice, title="Sensitive")

        await api.post(f"/v1/workflows/{workflow_id}/start", headers=alice)
        await api.post("/internal/worker/tick", headers=signed_headers("worker-secret"), json={})

        pending = (await api.get("/v1/approvals", headers=alice)).json()["items"]
        assert len(pending) == 1
        approval_id = pending[0]["id"]
        assert (await api.get("/v1/approvals", headers=bob)).json()["items"] == []
        assert (await api.get(f"/v1/approvals/{approval_id}", headers=bob)).status_code == 404
        assert (
            await api.post(f"/v1/approvals/{approval_id}/approve", headers=bob)
        ).status_code == 404

        approved = await api.post(f"/v1/approvals/{approval_id}/approve", headers=alice)
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"

        final_tick = await api.post(
            "/internal/worker/tick", headers=signed_headers("worker-secret"), json={}
        )
        assert final_tick.json()["action"] == "workflow_completed"
        workflow = await api.get(f"/v1/workflows/{workflow_id}", headers=alice)
        assert workflow.json()["status"] == "completed"


# -- helpers ----------------------------------------------------------------


async def grant_memory_permission(api, headers) -> None:
    await api.put(
        "/v1/tools/system.get_current_time/permission",
        headers=headers,
        json={"decision": "allowed"},
    )


async def create_workflow(api, headers, *, title="Workflow") -> str:
    plan = (
        await api.post(
            "/v1/workflows/plan", headers=headers, json={"instruction": "what time is it"}
        )
    ).json()
    response = await api.post("/v1/workflows", headers=headers, json={"title": title, "plan": plan})
    assert response.status_code == 201, response.text
    return response.json()["id"]
