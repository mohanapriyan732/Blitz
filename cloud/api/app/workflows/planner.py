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
from app.tools.base import (
    ToolPermissionDecision,
    ToolPermissionRecord,
    ToolRiskLevel,
)
from app.tools.hashing import argument_hash
from app.tools.permissions import evaluate_permission
from app.tools.registry import ToolNotFound, ToolRegistry

logger = logging.getLogger("blitz.workflows.planner")

MAX_PLAN_STEPS = 8
MAX_CONSTRAINTS = 10
MAX_QUESTIONS = 3

_RISK_RANK = {
    ToolRiskLevel.LOW: 1,
    ToolRiskLevel.MEDIUM: 2,
    ToolRiskLevel.HIGH: 3,
    ToolRiskLevel.CRITICAL: 4,
}
_RISK_NAME = {
    1: "low",
    2: "medium",
    3: "high",
    4: "critical",
}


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
    # M11: planning metadata. Risk is recomputed server-side from tool
    # definitions, never trusted from the model.
    intent: str = Field(default="", max_length=100)
    constraints: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _feasible_shape(self):
        if len(self.steps) > MAX_PLAN_STEPS:
            raise ValueError("too many steps")
        if self.needs_clarification:
            if self.steps:
                raise ValueError("a clarification request cannot contain steps")
            if not self.questions:
                raise ValueError("a clarification request needs questions")
            if len(self.questions) > MAX_QUESTIONS:
                raise ValueError("too many questions")
            return self
        if self.questions:
            raise ValueError("questions require needs_clarification")
        if self.feasible and not self.steps:
            raise ValueError("a feasible plan needs at least one step")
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
- Extract the intent (a few words) and concrete constraints (deadline, time
  window, budget, people, location) stated or clearly implied by the request.
- Resolve relative dates ("tomorrow", "next week") against the current UTC time
  given to you. Never invent a date or timezone the user did not imply; ask
  instead.
- If essential information is missing (time, recipient, which item, target
  date), set needs_clarification=true and ask at most 3 short questions.
  Do NOT guess and do NOT return steps in that case.

Return ONLY JSON:
{"goal": string, "feasible": boolean, "explanation": string,
 "intent": string, "constraints": [string],
 "needs_clarification": boolean, "questions": [string],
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
        return await self._generate(user_id, instruction)

    async def clarify(
        self,
        user_id,
        request_text: str,
        questions: list[str],
        answers: list[str],
    ) -> WorkflowPlanResponse:
        """One additional bounded LLM call using the stored questions/answers."""
        pairs = "\n".join(
            f"Q: {question}\nA: {answer}"
            for question, answer in zip(questions, answers, strict=False)
        )
        instruction = (
            f"Original request:\n<request>{request_text}</request>\n\n"
            f"Clarification answers:\n{pairs}\n\n"
            "Produce the final plan now. Do not repeat the questions."
        )
        return await self._generate(user_id, instruction)

    async def _generate(self, user_id, instruction: str) -> WorkflowPlanResponse:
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
                    content=(
                        f"Current UTC time: {datetime.now(UTC).isoformat()}\n"
                        f"<request>{instruction}</request>\n\nAvailable tools:\n{catalog}"
                    ),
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
        intent = draft.intent.strip()[:100]
        constraints = _clean_constraints(draft.constraints)
        if draft.needs_clarification:
            questions = [question.strip()[:300] for question in draft.questions if question.strip()]
            if not questions:
                raise PlannerError("The planner returned an empty question.")
            return WorkflowPlanResponse(
                feasible=True,
                goal=draft.goal,
                explanation=draft.explanation,
                steps=[],
                intent=intent,
                constraints=constraints,
                needs_clarification=True,
                questions=questions[:MAX_QUESTIONS],
            )
        if not draft.feasible:
            return WorkflowPlanResponse(
                feasible=False,
                goal=draft.goal,
                explanation=draft.explanation
                or "This request cannot be handled with the available tools yet.",
                steps=[],
                intent=intent,
                constraints=constraints,
            )
        return self.validate_steps(
            user_id,
            goal=draft.goal,
            steps=[
                (step.sequence, step.tool_id, step.arguments, step.depends_on, step.reason)
                for step in draft.steps
            ],
            permissions=permissions,
            intent=intent,
            constraints=constraints,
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
            intent=plan.intent,
            constraints=plan.constraints,
        )

    def validate_steps(
        self,
        user_id,
        *,
        goal: str,
        steps: list[tuple[int, str, dict, list[int], str]],
        permissions: dict[str, ToolPermissionRecord],
        intent: str = "",
        constraints: list[str] | None = None,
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
        max_risk = 1
        for sequence, tool_id, arguments, depends_on, reason in sorted(steps):
            try:
                registered = self._registry.resolve(tool_id)
            except ToolNotFound as exc:
                raise PlannerError(f"Tool '{tool_id}' is not available.") from exc
            definition = registered.definition
            if not definition.enabled:
                raise PlannerError(f"Tool '{tool_id}' is disabled.")
            max_risk = max(max_risk, _RISK_RANK[definition.risk_level])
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
        return WorkflowPlanResponse(
            feasible=True,
            goal=goal,
            explanation="",
            steps=validated,
            intent=intent,
            constraints=constraints or [],
            risk_level=_RISK_NAME[max_risk],
            approval_steps=[step.sequence for step in validated if step.requires_approval],
        )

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


def _clean_constraints(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        text = value.strip()
        if not text:
            continue
        cleaned.append(text[:300])
        if len(cleaned) >= MAX_CONSTRAINTS:
            break
    return cleaned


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
