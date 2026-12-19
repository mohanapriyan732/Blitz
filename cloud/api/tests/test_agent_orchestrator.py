"""M13 multi-agent orchestration: bounded calls, durable checkpoints, safety."""

import asyncio
import json
from dataclasses import replace

from app.agents.orchestrator import GRAPH, AgentOrchestrator
from app.llm import LLMUsage, ProviderError, ProviderErrorKind
from app.repositories import agent_runs, tool_execution_records
from app.services.memory import MemoryService
from app.tools.base import ToolPermissionTier
from app.tools.catalog import build_default_registry
from app.tools.gateway import ToolGateway
from app.tools.registry import ToolRegistry
from tests.fakes import FakeLLMProvider, echo_definition, make_router
from tests.workflow_helpers import grant


def agent_json(summary="ok", **overrides):
    payload = {
        "summary": summary,
        "findings": [],
        "uncertainties": [],
        "handoff": "continue",
        "questions": [],
        "proposed_tool_calls": [],
        "confidence": 0.5,
    }
    payload.update(overrides)
    return json.dumps(payload)


def orchestrator(db, settings, provider, *, registry=None, gateway=None):
    registry = registry or build_default_registry()
    gateway = gateway or ToolGateway(registry=registry, db=db, settings=settings)
    return AgentOrchestrator(
        db=db,
        router=make_router(provider),
        registry=registry,
        gateway=gateway,
        memory=MemoryService(settings),
        settings=settings,
    )


def full_script(final="verified"):
    return [
        agent_json("plan"),
        agent_json("research"),
        agent_json("analysis"),
        agent_json(final, handoff="done"),
    ]


async def test_run_completes_after_bounded_steps(db, users, api_settings):
    provider = FakeLLMProvider(script=full_script())
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "summarize my week")
    assert run.status == "queued"
    assert run.max_calls == len(GRAPH) + 2

    for _ in range(len(GRAPH)):
        result = await service.tick()
        assert result.claimed == 1

    final = await service.get(users["alice"], run.id)
    assert final.status == "completed"
    assert final.calls_used == len(GRAPH)
    assert [step.role for step in final.steps] == [
        "planning",
        "research",
        "analysis",
        "verification",
    ]
    assert final.result is not None and final.result.get("summary") == "verified"


async def test_call_budget_stops_the_run(db, users, api_settings):
    settings = replace(api_settings, agent_max_calls=2)
    provider = FakeLLMProvider(script=full_script())
    service = orchestrator(db, settings, provider)
    run = await service.create_run(users["alice"], "summarize my week")

    for _ in range(3):
        await service.tick()

    final = await service.get(users["alice"], run.id)
    assert final.status == "failed"
    assert final.error == "Agent call budget reached"
    assert final.calls_used == 2


async def test_cancelled_run_is_not_advanced(db, users, api_settings):
    provider = FakeLLMProvider(script=full_script())
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "summarize my week")
    cancelled = await service.cancel(users["alice"], run.id)
    assert cancelled.status == "cancelled"

    result = await service.tick()
    assert result.claimed == 0
    assert provider.generate_calls == 0


async def test_waiting_user_then_resume(db, users, api_settings):
    settings = replace(api_settings, agent_max_calls=6)
    provider = FakeLLMProvider(
        script=[
            agent_json("plan"),
            agent_json("research", handoff="needs_user_input", questions=["Which account?"]),
            agent_json("research done"),
            agent_json("analysis"),
            agent_json("verified", handoff="done"),
        ]
    )
    service = orchestrator(db, settings, provider)
    run = await service.create_run(users["alice"], "check my mail")

    await service.tick()
    await service.tick()
    waiting = await service.get(users["alice"], run.id)
    assert waiting.status == "waiting_user"
    assert waiting.result["questions"] == ["Which account?"]

    resumed = await service.resume(users["alice"], run.id, "Use the work account")
    assert resumed.status == "queued"
    for _ in range(3):
        await service.tick()

    final = await service.get(users["alice"], run.id)
    assert final.status == "completed"
    # Unique step sequence per LLM call, including the repeated research role.
    assert [step.sequence for step in final.steps] == [1, 2, 3, 4, 5]
    assert any(
        "Use the work account" in request.messages[-1].content for request in provider.requests
    )


async def test_run_survives_a_new_orchestrator_instance(db, users, api_settings):
    first = orchestrator(db, api_settings, FakeLLMProvider(script=[agent_json("plan")]))
    run = await first.create_run(users["alice"], "summarize my week")
    await first.tick()

    second = orchestrator(
        db,
        api_settings,
        FakeLLMProvider(script=[agent_json("r"), agent_json("a"), agent_json("v")]),
    )
    for _ in range(3):
        await second.tick()

    final = await second.get(users["alice"], run.id)
    assert final.status == "completed"
    assert len(final.steps) == 4


async def test_concurrent_claims_do_not_double_advance(db, users, api_settings):
    provider = FakeLLMProvider(script=full_script())
    service = orchestrator(db, api_settings, provider)
    await service.create_run(users["alice"], "summarize my week")

    async def claim():
        async with db.transaction() as conn:
            return await agent_runs.claim(conn, lease_seconds=60)

    results = await asyncio.gather(claim(), claim())
    assert len([result for result in results if result is not None]) == 1


async def test_disallowed_tool_call_is_never_executed(db, users, api_settings):
    provider = FakeLLMProvider(
        script=[
            agent_json("plan"),
            agent_json(
                "research",
                proposed_tool_calls=[{"tool_id": "email.send", "arguments": {}}],
            ),
        ]
    )
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "send mail")
    await service.tick()
    await service.tick()

    async with db.connection() as conn:
        steps = await agent_runs.steps(conn, users["alice"], run.id)
        executions = await conn.fetchval(
            "select count(*) from public.tool_execution_records where user_id = $1",
            users["alice"],
        )
    assert steps[1].tool_results[0]["status"] == "rejected"
    assert "not allowed" in steps[1].tool_results[0]["reason"]
    assert executions == 0


async def test_read_only_tool_executes_through_the_gateway(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(
        script=[
            agent_json("plan"),
            agent_json(
                "research",
                proposed_tool_calls=[{"tool_id": "system.get_current_time", "arguments": {}}],
            ),
        ]
    )
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "what time is it")
    await service.tick()
    await service.tick()

    async with db.connection() as conn:
        steps = await agent_runs.steps(conn, users["alice"], run.id)
        records = await tool_execution_records.list_page(conn, users["alice"], limit=10, offset=0)
    assert steps[1].tool_results[0]["status"] == "succeeded"
    assert records[0][0].tool_id == "system.get_current_time"


async def test_non_read_only_tool_is_refused_even_if_allowlisted(db, users, api_settings):
    registry = ToolRegistry()
    registry.register(
        echo_definition(
            tool_id="system.get_current_time", permission=ToolPermissionTier.REVERSIBLE
        ),
        None,
    )
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(
        script=[
            agent_json("plan"),
            agent_json(
                "research",
                proposed_tool_calls=[{"tool_id": "system.get_current_time", "arguments": {}}],
            ),
        ]
    )
    service = orchestrator(db, api_settings, provider, registry=registry)
    run = await service.create_run(users["alice"], "do something")
    await service.tick()
    await service.tick()

    async with db.connection() as conn:
        steps = await agent_runs.steps(conn, users["alice"], run.id)
    assert steps[1].tool_results[0]["status"] == "rejected"
    assert "approval" in steps[1].tool_results[0]["reason"]


async def test_unreadable_output_fails_safely(db, users, api_settings):
    provider = FakeLLMProvider(script=[agent_json("plan"), "definitely not json"])
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "summarize")
    await service.tick()
    await service.tick()

    final = await service.get(users["alice"], run.id)
    assert final.status == "failed"
    assert final.error == "The agent returned an unreadable result."


async def test_delegation_loop_is_structurally_impossible(db, users, api_settings):
    provider = FakeLLMProvider(
        script=[agent_json("plan"), agent_json("research", handoff="planning")]
    )
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "loop please")
    await service.tick()
    await service.tick()

    final = await service.get(users["alice"], run.id)
    assert final.status == "failed"
    assert len(final.steps) == 1  # invalid handoff never creates a second step
    assert provider.generate_calls == 2
    async with db.connection() as conn:
        stored = await agent_runs.get(conn, users["alice"], run.id)
    assert [str(role) for role in stored.graph] == [role.value for role in GRAPH]


async def test_agent_cannot_inject_graph_fields(db, users, api_settings):
    provider = FakeLLMProvider(
        script=[agent_json("plan"), agent_json("research", next_agent="planning")]
    )
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "hijack")
    await service.tick()
    await service.tick()
    assert (await service.get(users["alice"], run.id)).status == "failed"


async def test_conflicting_verification_asks_the_user(db, users, api_settings):
    provider = FakeLLMProvider(
        script=[
            agent_json("plan"),
            agent_json("research", findings=["A"]),
            agent_json("analysis", findings=["B"]),
            agent_json(
                "verification",
                handoff="needs_user_input",
                questions=["A and B conflict. Which is correct?"],
            ),
        ]
    )
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "resolve this")
    for _ in range(4):
        await service.tick()

    final = await service.get(users["alice"], run.id)
    assert final.status == "waiting_user"
    assert final.result["questions"] == ["A and B conflict. Which is correct?"]
    assert (await service.tick()).claimed == 0


async def test_provider_failure_marks_run_failed(db, users, api_settings):
    provider = FakeLLMProvider(script=[ProviderError("fake", ProviderErrorKind.UNAVAILABLE)])
    service = orchestrator(db, api_settings, provider)
    run = await service.create_run(users["alice"], "summarize")
    await service.tick()

    final = await service.get(users["alice"], run.id)
    assert final.status == "failed"
    assert final.error == "The AI provider is unavailable."


async def test_token_budget_is_enforced(db, users, api_settings):
    settings = replace(api_settings, agent_max_output_tokens=2_400)
    provider = FakeLLMProvider(script=[agent_json("plan")], usage=LLMUsage(output_tokens=3_000))
    service = orchestrator(db, settings, provider)
    run = await service.create_run(users["alice"], "summarize")
    await service.tick()

    final = await service.get(users["alice"], run.id)
    assert final.status == "failed"
    assert final.error == "Agent token budget reached"
    assert final.output_tokens_used == 3_000


async def test_api_lifecycle_and_isolation(chat_client_factory, users, auth_headers, fake_jwks):
    provider = FakeLLMProvider(script=[])
    async with chat_client_factory(provider) as client:
        alice = auth_headers(users["alice"])
        bob = auth_headers(users["bob"])
        created = await client.post(
            "/v1/agents/runs", headers=alice, json={"request": "summarize my week"}
        )
        assert created.status_code == 201, created.text
        run = created.json()
        assert run["status"] == "queued"

        listed = await client.get("/v1/agents/runs", headers=alice)
        assert [item["id"] for item in listed.json()["items"]] == [run["id"]]
        assert (await client.get(f"/v1/agents/runs/{run['id']}", headers=bob)).status_code == 404
        assert (
            await client.post(f"/v1/agents/runs/{run['id']}/cancel", headers=bob)
        ).status_code == 404
        assert (
            await client.post(
                f"/v1/agents/runs/{run['id']}/resume", headers=bob, json={"answer": "x"}
            )
        ).status_code == 404

        cancelled = await client.post(f"/v1/agents/runs/{run['id']}/cancel", headers=alice)
        assert cancelled.json()["status"] == "cancelled"
