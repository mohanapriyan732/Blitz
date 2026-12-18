"""LLM-backed workflow planning with strict validation.

The planner only *proposes*: it never executes a tool, never mutates the
registry and never creates approvals. Every step is validated against the
registry, the tool input schema and the user's current permissions.
"""

import json
import logging
from datetime import UTC, datetime

from pydantic import BaseModel, Field, ValidationError, model_validator

from app.config import Settings
from app.contracts import WorkflowPlanResponse, WorkflowPlanStep
from app.db import Database
from app.llm import (
    AllProvidersFailed,
    ChatMessage,
    LLMRequest,
    ProviderRouter,
)
from app.repositories import provider_usage, tool_permissions
from app.tools.base import ToolPermissionDecision, ToolPermissionRecord
from app.tools.hashing import argument_hash
from app.tools.permissions import evaluate_permission
from app.tools.registry import ToolNotFound, ToolRegistry

logger = logging.getLogger("blitz.workflows.planner")

MAX_PLAN_STEPS = 8


class PlannerError(Exception):
    """A safe, user-facing planning failure."""


class PlannerUnavailable(PlannerError):
    """The LLM backend is unreachable or rate limited."""


class PlannedStep(BaseModel):
    sequence: int = Field(ge=1, le=MAX_PLAN_STEPS)
    tool_id: str = Field(min_length=3, max_length=100)
    arguments: dict = Field(default_factory=dict)
    depends_on: list[int] = Field(default_factory=list)
    reason: str = Field(default="", max_length=500)


class PlanDraft(BaseModel):
    goal: str = Field(min_length=1, max_length=1000)
    feasible: bool = True
    explanation: str = Field(default="", max_length=1000)
    steps: list[PlannedStep] = Field(default_factory=list)

    @model_validator(mode="after")
    def _feasible_shape(self):
        if self.feasible and not self.steps:
            raise ValueError("a feasible plan needs at least one step")
        if len(self.steps) > MAX_PLAN_STEPS:
            raise ValueError("too many steps")
        return self


_SYSTEM = """You are the BLITZ workflow planner.
Convert the user's request into a short workflow that uses ONLY the listed tools.

Rules:
- Use at most 8 steps.
- Every step must reference one listed tool id exactly.
- Arguments must match the tool's input schema; do not invent fields.
- depends_on lists sequence numbers of steps that must finish first.
- Dependencies must be acyclic and reference existing steps.
- Never invent tools or capabilities.
- You are planning only: you cannot execute anything.

Return ONLY JSON:
{"goal": string, "feasible": boolean, "explanation": string,
 "steps": [{"sequence": int, "tool_id": string, "arguments": object,
            "depends_on": [int], "reason": string}]}
If the request cannot be handled with the listed tools, set feasible=false,
explain the limitation, and return no steps.
"""


class WorkflowPlanner:
    def __init__(
        self,
        *,
        db: Database,
        router: ProviderRouter,
        registry: ToolRegistry,
        settings: Settings,
    ) -> None:
        self._db = db
        self._router = router
        self._registry = registry
        self._settings = settings

    @property
    def max_attempts(self) -> int:
        return self._settings.workflow_max_attempts

    async def propose(self, user_id, instruction: str) -> WorkflowPlanResponse:
        async with self._db.connection() as conn:
            permission_rows = await tool_permissions.list_for_user(conn, user_id)
        permissions = {row.tool_id: row for row in permission_rows}

        catalog = "\n".join(
            f"- {tool.definition.tool_id} (v{tool.definition.version}, "
            f"{tool.definition.permission.value}): {tool.definition.description}\n"
            f"  input schema: {json.dumps(tool.definition.input_schema)}"
            for tool in self._registry.list()
            if tool.definition.enabled
        )
        request = LLMRequest(
            system=_SYSTEM,
            messages=[
                ChatMessage(
                    role="user",
                    content=(f"<request>{instruction}</request>\n\nAvailable tools:\n{catalog}"),
                )
            ],
            temperature=0.2,
            max_output_tokens=800,
            timeout_seconds=self._settings.llm_timeout_seconds,
        )
        try:
            response, attempts = await self._router.generate(request)
        except AllProvidersFailed as exc:
            await self._record_attempts(user_id, exc.attempts)
            raise PlannerUnavailable("The AI provider is unavailable right now.") from exc
        await self._record_attempts(user_id, attempts)

        draft = _parse_draft(response.text)
        if not draft.feasible:
            return WorkflowPlanResponse(
                feasible=False,
                goal=draft.goal,
                explanation=draft.explanation
                or "This request cannot be handled with the available tools yet.",
                steps=[],
            )
        return self.validate_steps(
            user_id,
            goal=draft.goal,
            steps=[
                (step.sequence, step.tool_id, step.arguments, step.depends_on, step.reason)
                for step in draft.steps
            ],
            permissions=permissions,
        )

    async def revalidate(self, user_id, plan: WorkflowPlanResponse) -> WorkflowPlanResponse:
        """Validate a client-submitted plan against the current state."""
        if not plan.feasible or not plan.steps:
            raise PlannerError("The plan is empty.")
        async with self._db.connection() as conn:
            permission_rows = await tool_permissions.list_for_user(conn, user_id)
        permissions = {row.tool_id: row for row in permission_rows}
        return self.validate_steps(
            user_id,
            goal=plan.goal,
            steps=[
                (step.sequence, step.tool_id, step.arguments, step.depends_on, step.reason)
                for step in plan.steps
            ],
            permissions=permissions,
        )

    def validate_steps(
        self,
        user_id,
        *,
        goal: str,
        steps: list[tuple[int, str, dict, list[int], str]],
        permissions: dict[str, ToolPermissionRecord],
    ) -> WorkflowPlanResponse:
        if not steps:
            raise PlannerError("The plan has no steps.")
        if len(steps) > MAX_PLAN_STEPS:
            raise PlannerError(f"A plan may have at most {MAX_PLAN_STEPS} steps.")

        sequences = sorted(step[0] for step in steps)
        if sequences != list(range(1, len(steps) + 1)):
            raise PlannerError("Step sequence numbers must be 1..N without gaps.")
        known = set(sequences)

        validated: list[WorkflowPlanStep] = []
        now = datetime.now(UTC)
        for sequence, tool_id, arguments, depends_on, reason in sorted(steps):
            try:
                registered = self._registry.resolve(tool_id)
            except ToolNotFound as exc:
                raise PlannerError(f"Tool '{tool_id}' is not available.") from exc
            definition = registered.definition
            if not definition.enabled:
                raise PlannerError(f"Tool '{tool_id}' is disabled.")
            try:
                parsed = definition.input_model.model_validate(arguments)
            except ValidationError as exc:
                fields = ", ".join(
                    ".".join(str(part) for part in error["loc"]) or "arguments"
                    for error in exc.errors()
                )
                raise PlannerError(f"Arguments for '{tool_id}' are invalid ({fields}).") from exc
            permission = evaluate_permission(definition, permissions.get(tool_id), now=now)
            if permission.decision in (
                ToolPermissionDecision.DENIED,
                ToolPermissionDecision.NOT_GRANTED,
            ):
                raise PlannerError(f"You have not granted permission for '{tool_id}'.")

            for dependency in depends_on:
                if dependency not in known:
                    raise PlannerError(f"Step {sequence} depends on unknown step {dependency}.")
                if dependency == sequence:
                    raise PlannerError(f"Step {sequence} cannot depend on itself.")

            validated.append(
                WorkflowPlanStep(
                    sequence=sequence,
                    tool_id=tool_id,
                    tool_version=definition.version,
                    arguments=parsed.model_dump(mode="json"),
                    argument_hash=argument_hash(parsed.model_dump(mode="json")),
                    depends_on=sorted(set(depends_on)),
                    requires_approval=permission.approval_required
                    or definition.effective_requires_approval,
                    reason=reason,
                )
            )

        _reject_cycles({step.sequence: set(step.depends_on) for step in validated})
        return WorkflowPlanResponse(feasible=True, goal=goal, explanation="", steps=validated)

    async def _record_attempts(self, user_id, attempts) -> None:
        if not attempts:
            return
        try:
            async with self._db.connection() as conn:
                await provider_usage.record_attempts(
                    conn, user_id, attempts, task_class="workflow_planning"
                )
        except Exception:
            logger.warning("planner usage recording failed")


def _parse_draft(text: str) -> PlanDraft:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    try:
        data = json.loads(cleaned)
        return PlanDraft.model_validate(data)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise PlannerError("The planner returned an unreadable plan.") from exc


def _reject_cycles(edges: dict[int, set[int]]) -> None:
    visiting: set[int] = set()
    done: set[int] = set()

    def visit(node: int) -> None:
        if node in done:
            return
        if node in visiting:
            raise PlannerError("The plan contains a circular dependency.")
        visiting.add(node)
        for dependency in edges.get(node, set()):
            visit(dependency)
        visiting.remove(node)
        done.add(node)

    for node in edges:
        visit(node)
