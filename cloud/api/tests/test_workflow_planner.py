"""Workflow planner: strict validation of LLM-proposed plans."""

import json

import pytest

from app.tools.base import ToolPermissionTier
from app.tools.registry import ToolRegistry
from app.workflows.planner import PlannerError, PlannerUnavailable, WorkflowPlanner
from tests.fakes import FakeLLMProvider, echo_definition, make_router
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


async def planner_for(db, settings, provider, registry=None):
    from app.tools.catalog import build_default_registry

    return WorkflowPlanner(
        db=db,
        router=make_router(provider),
        registry=registry or build_default_registry(),
        settings=settings,
    )


async def test_valid_plan_is_enriched(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    await grant(db, users["alice"], "memory.search")
    provider = FakeLLMProvider(
        script=[
            plan_json(
                [
                    raw_step(1),
                    raw_step(2, "memory.search", {"query": "tea"}, depends_on=[1]),
                ]
            )
        ]
    )
    planner = await planner_for(db, api_settings, provider)

    plan = await planner.propose(users["alice"], "what time is it and what do I like?")

    assert plan.feasible is True
    assert [step.sequence for step in plan.steps] == [1, 2]
    assert plan.steps[0].tool_version == "1.0.0"
    assert plan.steps[0].argument_hash
    assert plan.steps[1].depends_on == [1]
    assert plan.steps[1].requires_approval is False


async def test_unknown_tool_is_rejected(db, users, api_settings):
    provider = FakeLLMProvider(script=[plan_json([raw_step(1, "evil.shell")])])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError, match="not available"):
        await planner.propose(users["alice"], "run a shell")


async def test_invalid_arguments_are_rejected(db, users, api_settings):
    await grant(db, users["alice"], "memory.search")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1, "memory.search", {"query": ""})])])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError, match="invalid"):
        await planner.propose(users["alice"], "search")


async def test_missing_permission_is_rejected(db, users, api_settings):
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError, match="permission"):
        await planner.propose(users["alice"], "time")


async def test_circular_dependencies_are_rejected(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(
        script=[
            plan_json(
                [
                    raw_step(1, depends_on=[2]),
                    raw_step(2, depends_on=[1]),
                ]
            )
        ]
    )
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError, match="circular"):
        await planner.propose(users["alice"], "loop")


async def test_unknown_dependency_is_rejected(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1, depends_on=[5])])])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError, match="unknown step"):
        await planner.propose(users["alice"], "dangling")


async def test_too_many_steps_are_rejected(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(index) for index in range(1, 10)])])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError):
        await planner.propose(users["alice"], "many")


async def test_disabled_tool_is_rejected(db, users, api_settings):
    registry = ToolRegistry()
    registry.register(echo_definition(tool_id="test.disabled", enabled=False), None)
    await grant(db, users["alice"], "test.disabled")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1, "test.disabled", {"text": "hi"})])])
    planner = await planner_for(db, api_settings, provider, registry=registry)
    with pytest.raises(PlannerError, match="disabled"):
        await planner.propose(users["alice"], "use it")


async def test_sensitive_tool_requires_approval(db, users, api_settings):
    registry = ToolRegistry()
    registry.register(
        echo_definition(tool_id="test.sensitive", permission=ToolPermissionTier.SENSITIVE),
        None,
    )
    await grant(db, users["alice"], "test.sensitive")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1, "test.sensitive", {"text": "hi"})])])
    planner = await planner_for(db, api_settings, provider, registry=registry)

    plan = await planner.propose(users["alice"], "do something sensitive")

    assert plan.steps[0].requires_approval is True


async def test_infeasible_request_is_explained(db, users, api_settings):
    provider = FakeLLMProvider(
        script=[plan_json([], feasible=False, explanation="No browsing tool is available.")]
    )
    planner = await planner_for(db, api_settings, provider)

    plan = await planner.propose(users["alice"], "browse the web")

    assert plan.feasible is False
    assert plan.steps == []
    assert "No browsing tool" in plan.explanation


async def test_provider_failure_raises_unavailable(db, users, api_settings):
    from app.llm import ProviderError, ProviderErrorKind

    provider = FakeLLMProvider(script=[ProviderError("fake", ProviderErrorKind.UNAVAILABLE)])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerUnavailable):
        await planner.propose(users["alice"], "anything")


async def test_garbage_output_is_rejected(db, users, api_settings):
    provider = FakeLLMProvider(script=["this is not json"])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError, match="unreadable"):
        await planner.propose(users["alice"], "anything")


async def test_client_plan_is_revalidated(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    planner = await planner_for(db, api_settings, provider)
    plan = await planner.propose(users["alice"], "time")

    assert (await planner.revalidate(users["alice"], plan)).steps[0].tool_id == (
        "system.get_current_time"
    )

    tampered = plan.model_copy(deep=True)
    tampered.steps[0].tool_id = "evil.shell"
    with pytest.raises(PlannerError):
        await planner.revalidate(users["alice"], tampered)


async def test_clarification_is_returned_without_steps(db, users, api_settings):
    provider = FakeLLMProvider(
        script=[
            plan_json(
                [],
                needs_clarification=True,
                questions=["What time?"],
                intent="schedule",
            )
        ]
    )
    planner = await planner_for(db, api_settings, provider)

    plan = await planner.propose(users["alice"], "remind me")

    assert plan.needs_clarification is True
    assert plan.questions == ["What time?"]
    assert plan.steps == []
    assert plan.intent == "schedule"


async def test_risk_and_approval_metadata_are_computed(db, users, api_settings):
    await grant(db, users["alice"], "calendar.cancel")
    provider = FakeLLMProvider(
        script=[plan_json([raw_step(1, "calendar.cancel", {"event_id": "e1"})])]
    )
    planner = await planner_for(db, api_settings, provider)

    plan = await planner.propose(users["alice"], "cancel it")

    assert plan.risk_level == "high"
    assert plan.approval_steps == [1]
    assert plan.steps[0].requires_approval is True


async def test_constraints_are_bounded(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)], constraints=["x" * 400] * 12)])
    planner = await planner_for(db, api_settings, provider)

    plan = await planner.propose(users["alice"], "do it")

    assert len(plan.constraints) == 10
    assert all(len(constraint) <= 300 for constraint in plan.constraints)


async def test_prompt_includes_current_time(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    planner = await planner_for(db, api_settings, provider)

    await planner.propose(users["alice"], "what time is it")

    assert "Current UTC time:" in provider.requests[-1].messages[-1].content


async def test_clarify_uses_stored_questions_and_answers(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    provider = FakeLLMProvider(script=[plan_json([raw_step(1)])])
    planner = await planner_for(db, api_settings, provider)

    plan = await planner.clarify(users["alice"], "what time is it", ["Which day?"], ["tomorrow"])

    assert plan.feasible is True
    content = provider.requests[-1].messages[-1].content
    assert "Which day?" in content
    assert "tomorrow" in content


async def test_clarification_without_questions_is_rejected(db, users, api_settings):
    provider = FakeLLMProvider(script=[plan_json([], needs_clarification=True, questions=[])])
    planner = await planner_for(db, api_settings, provider)
    with pytest.raises(PlannerError):
        await planner.propose(users["alice"], "remind me")
