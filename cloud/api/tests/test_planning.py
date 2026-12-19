"""M11 planning lifecycle: persisted previews, clarification and execution."""

import asyncio
import json

from app.contracts import WorkflowPlanResponse
from app.errors import ApiError
from app.planning.service import PlanningService
from app.repositories import plan_drafts
from app.workflows.planner import WorkflowPlanner
from app.workflows.service import WorkflowService
from tests.fakes import FakeLLMProvider, make_router
from tests.workflow_helpers import grant


def plan_json(
    steps,
    *,
    goal="Do it",
    feasible=True,
    explanation="",
    intent="",
    constraints=None,
    needs_clarification=False,
    questions=None,
):
    return json.dumps(
        {
            "goal": goal,
            "feasible": feasible,
            "explanation": explanation,
            "intent": intent,
            "constraints": constraints or [],
            "needs_clarification": needs_clarification,
            "questions": questions or [],
            "steps": steps,
        }
    )


def raw_step(sequence, tool_id="system.get_current_time", arguments=None, depends_on=None):
    return {
        "sequence": sequence,
        "tool_id": tool_id,
        "arguments": arguments or {},
        "depends_on": depends_on or [],
        "reason": "test",
    }


async def test_preview_persists_and_execute_runs_without_an_llm_call(
    chat_client_factory, db, users, auth_headers, fake_jwks
):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)], goal="Check time", intent="query")])
    async with chat_client_factory(provider) as client:
        headers = auth_headers(users["alice"])
        preview = await client.post(
            "/v1/plans/preview", headers=headers, json={"instruction": "what time is it"}
        )
        assert preview.status_code == 200, preview.text
        draft = preview.json()
        assert draft["status"] == "ready"
        assert draft["plan"]["intent"] == "query"
        assert draft["plan"]["steps"][0]["sequence"] == 1

        executed = await client.post(f"/v1/plans/{draft['id']}/execute", headers=headers)
        assert executed.status_code == 200, executed.text
        body = executed.json()
        assert body["workflow_id"]
        assert body["execution"]["status"] in ("pending", "running")

        fetched = await client.get(f"/v1/plans/{draft['id']}", headers=headers)
        assert fetched.json()["status"] == "executed"
        assert str(fetched.json()["workflow_id"]) == body["workflow_id"]
        # Exactly one LLM call for preview; execution reuses the stored plan.
        assert len(provider.requests) == 1


async def test_clarification_round_trip(chat_client_factory, db, users, auth_headers, fake_jwks):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(
        script=[
            plan_json([], needs_clarification=True, questions=["Which day?"]),
            plan_json([raw_step(1)]),
        ]
    )
    async with chat_client_factory(provider) as client:
        headers = auth_headers(users["alice"])
        preview = (
            await client.post(
                "/v1/plans/preview", headers=headers, json={"instruction": "check time"}
            )
        ).json()
        assert preview["status"] == "needs_clarification"
        assert preview["questions"] == ["Which day?"]

        mismatch = await client.post(
            f"/v1/plans/{preview['id']}/clarify", headers=headers, json={"answers": ["a", "b"]}
        )
        assert mismatch.status_code == 422

        clarified = await client.post(
            f"/v1/plans/{preview['id']}/clarify",
            headers=headers,
            json={"answers": ["tomorrow"]},
        )
        assert clarified.status_code == 200, clarified.text
        assert clarified.json()["status"] == "ready"
        assert "tomorrow" in provider.requests[-1].messages[-1].content


async def test_cannot_execute_before_clarification(
    chat_client_factory, db, users, auth_headers, fake_jwks
):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(
        script=[plan_json([], needs_clarification=True, questions=["Which day?"])]
    )
    async with chat_client_factory(provider) as client:
        headers = auth_headers(users["alice"])
        preview = (
            await client.post(
                "/v1/plans/preview", headers=headers, json={"instruction": "check time"}
            )
        ).json()
        response = await client.post(f"/v1/plans/{preview['id']}/execute", headers=headers)
    assert response.status_code == 409


async def test_plans_are_user_scoped(chat_client_factory, db, users, auth_headers, fake_jwks):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    async with chat_client_factory(provider) as client:
        alice = auth_headers(users["alice"])
        bob = auth_headers(users["bob"])
        draft = (
            await client.post("/v1/plans/preview", headers=alice, json={"instruction": "time"})
        ).json()

        assert (await client.get(f"/v1/plans/{draft['id']}", headers=bob)).status_code == 404
        assert (
            await client.post(f"/v1/plans/{draft['id']}/execute", headers=bob)
        ).status_code == 404
        assert (
            await client.post(
                f"/v1/plans/{draft['id']}/clarify", headers=bob, json={"answers": ["x"]}
            )
        ).status_code == 404
        assert (await client.delete(f"/v1/plans/{draft['id']}", headers=bob)).status_code == 404
        assert (await client.get(f"/v1/plans/{draft['id']}", headers=alice)).status_code == 200


async def test_discard_and_double_execute(chat_client_factory, db, users, auth_headers, fake_jwks):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)]), plan_json([raw_step(1)])])
    async with chat_client_factory(provider) as client:
        headers = auth_headers(users["alice"])
        first = (
            await client.post("/v1/plans/preview", headers=headers, json={"instruction": "task a"})
        ).json()
        second = (
            await client.post("/v1/plans/preview", headers=headers, json={"instruction": "task b"})
        ).json()
        assert "id" in first and "id" in second, (first, second)

        assert (await client.delete(f"/v1/plans/{first['id']}", headers=headers)).status_code == 204
        assert (
            await client.post(f"/v1/plans/{first['id']}/execute", headers=headers)
        ).status_code == 409

        assert (
            await client.post(f"/v1/plans/{second['id']}/execute", headers=headers)
        ).status_code == 200
        assert (
            await client.post(f"/v1/plans/{second['id']}/execute", headers=headers)
        ).status_code == 409
        assert (
            await client.delete(f"/v1/plans/{second['id']}", headers=headers)
        ).status_code == 409


async def test_permission_revoked_after_preview_blocks_execution(
    chat_client_factory, db, users, auth_headers, fake_jwks
):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    async with chat_client_factory(provider) as client:
        headers = auth_headers(users["alice"])
        preview_response = await client.post(
            "/v1/plans/preview", headers=headers, json={"instruction": "check time"}
        )
        assert preview_response.status_code == 200, preview_response.text
        draft = preview_response.json()
        async with db.connection() as conn:
            await conn.execute(
                "delete from public.tool_permissions where user_id = $1", users["alice"]
            )
        response = await client.post(f"/v1/plans/{draft['id']}/execute", headers=headers)
    assert response.status_code == 422


async def test_list_is_paginated(chat_client_factory, db, users, auth_headers, fake_jwks):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)]) for _ in range(3)])
    async with chat_client_factory(provider) as client:
        headers = auth_headers(users["alice"])
        for index in range(3):
            await client.post(
                "/v1/plans/preview", headers=headers, json={"instruction": f"task {index}"}
            )
        first = (await client.get("/v1/plans?limit=2", headers=headers)).json()
        second = (await client.get("/v1/plans?limit=2&offset=2", headers=headers)).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    assert len(second["items"]) == 1 and second["has_more"] is False


async def test_concurrent_execute_creates_one_execution(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    router = make_router(FakeLLMProvider(script=[]))
    from app.tools.catalog import build_default_registry

    planner = WorkflowPlanner(
        db=db, router=router, registry=build_default_registry(), settings=api_settings
    )
    workflows = WorkflowService(db=db, planner=planner)
    service = PlanningService(db=db, planner=planner, workflows=workflows)
    plan = WorkflowPlanResponse(
        feasible=True,
        goal="Check time",
        steps=[
            {
                "sequence": 1,
                "tool_id": "system.get_current_time",
                "tool_version": "1.0.0",
                "arguments": {},
                "argument_hash": "0" * 64,
                "depends_on": [],
                "requires_approval": False,
                "reason": "",
            }
        ],
    )
    async with db.transaction() as conn:
        draft = await plan_drafts.create(
            conn,
            users["alice"],
            request="check time",
            status="ready",
            plan=plan.model_dump(mode="json"),
            questions=[],
        )

    results = await asyncio.gather(
        service.execute(users["alice"], draft.id),
        service.execute(users["alice"], draft.id),
        return_exceptions=True,
    )
    successes = [result for result in results if not isinstance(result, Exception)]
    failures = [result for result in results if isinstance(result, Exception)]
    assert len(successes) == 1
    assert len(failures) == 1 and isinstance(failures[0], ApiError)

    async with db.connection() as conn:
        executions = await conn.fetchval(
            "select count(*) from public.workflow_executions where user_id = $1",
            users["alice"],
        )
        active = await conn.fetchval(
            "select count(*) from public.workflows where user_id = $1 and status <> 'cancelled'",
            users["alice"],
        )
        stored = await conn.fetchval(
            "select workflow_id from public.plan_drafts where id = $1", draft.id
        )
    assert executions == 1
    assert active == 1
    assert stored is not None
