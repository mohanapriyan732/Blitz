"""Planning lifecycle: LLM preview, clarification, persisted state, execution.

The planner proposes; the existing WorkflowService revalidates and the worker
executes through the ToolGateway. This service never calls a tool itself and
never bypasses permissions or approvals.
"""

from uuid import UUID

from app.contracts import (
    PlanDraftResponse,
    PlanExecutionResponse,
    WorkflowCreate,
    WorkflowPlanResponse,
)
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.repositories import plan_drafts
from app.workflows.planner import PlannerError, PlannerUnavailable, WorkflowPlanner
from app.workflows.service import WorkflowService


class PlanningService:
    def __init__(
        self, *, db: Database, planner: WorkflowPlanner, workflows: WorkflowService
    ) -> None:
        self._db = db
        self._planner = planner
        self._workflows = workflows

    def _response(self, record: plan_drafts.PlanDraftRecord) -> PlanDraftResponse:
        return PlanDraftResponse(
            id=record.id,
            status=record.status,
            request=record.request,
            plan=WorkflowPlanResponse.model_validate(record.plan),
            questions=[str(question) for question in record.questions],
            answers=[str(answer) for answer in record.answers],
            workflow_id=record.workflow_id,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    async def _propose(self, awaitable) -> WorkflowPlanResponse:
        try:
            return await awaitable
        except PlannerUnavailable as exc:
            raise ApiError(503, ErrorCode.PROVIDER_UNAVAILABLE, str(exc)) from exc
        except PlannerError as exc:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, str(exc)) from exc

    async def preview(self, user_id: UUID, request: str) -> PlanDraftResponse:
        """Exactly one LLM call; the validated result is persisted before return."""
        plan = await self._propose(self._planner.propose(user_id, request))
        status = "needs_clarification" if plan.needs_clarification else "ready"
        async with self._db.transaction() as conn:
            record = await plan_drafts.create(
                conn,
                user_id,
                request=request,
                status=status,
                plan=plan.model_dump(mode="json"),
                questions=plan.questions,
            )
        return self._response(record)

    async def get(self, user_id: UUID, draft_id: UUID) -> PlanDraftResponse:
        async with self._db.connection() as conn:
            record = await plan_drafts.get(conn, user_id, draft_id)
        if record is None:
            raise not_found("Plan")
        return self._response(record)

    async def list_drafts(
        self, user_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[PlanDraftResponse], bool]:
        async with self._db.connection() as conn:
            records, has_more = await plan_drafts.list_page(
                conn, user_id, limit=limit, offset=offset
            )
        return [self._response(record) for record in records], has_more

    async def clarify(self, user_id: UUID, draft_id: UUID, answers: list[str]) -> PlanDraftResponse:
        """One additional LLM call; stored questions/answers stay the source of truth."""
        async with self._db.connection() as conn:
            record = await plan_drafts.get(conn, user_id, draft_id)
        if record is None:
            raise not_found("Plan")
        if record.status != "needs_clarification":
            raise ApiError(409, ErrorCode.CONFLICT, "Plan is not awaiting clarification")
        questions = [str(question) for question in record.questions]
        if len(answers) != len(questions):
            raise ApiError(
                422,
                ErrorCode.VALIDATION_ERROR,
                f"Answer all {len(questions)} question(s) in order.",
            )
        cleaned = [answer.strip()[:500] for answer in answers]
        if any(not answer for answer in cleaned):
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Answers cannot be empty.")
        plan = await self._propose(
            self._planner.clarify(user_id, record.request, questions, cleaned)
        )
        status = "needs_clarification" if plan.needs_clarification else "ready"
        async with self._db.transaction() as conn:
            updated = await plan_drafts.update(
                conn,
                user_id,
                draft_id,
                status=status,
                plan=plan.model_dump(mode="json"),
                questions=plan.questions,
                answers=cleaned,
            )
        if updated is None:
            raise not_found("Plan")
        return self._response(updated)

    async def discard(self, user_id: UUID, draft_id: UUID) -> None:
        async with self._db.transaction() as conn:
            record = await plan_drafts.get(conn, user_id, draft_id)
            if record is None:
                raise not_found("Plan")
            if record.status == "executed":
                raise ApiError(409, ErrorCode.CONFLICT, "An executed plan cannot be discarded")
            await plan_drafts.update(conn, user_id, draft_id, status="discarded")

    async def execute(self, user_id: UUID, draft_id: UUID) -> PlanExecutionResponse:
        """Zero LLM calls: revalidate the stored plan and run it durably."""
        async with self._db.connection() as conn:
            record = await plan_drafts.get(conn, user_id, draft_id)
        if record is None:
            raise not_found("Plan")
        if record.status != "ready":
            raise ApiError(409, ErrorCode.CONFLICT, "Plan is not ready to execute")
        plan = WorkflowPlanResponse.model_validate(record.plan)
        if plan.needs_clarification or not plan.steps:
            raise ApiError(409, ErrorCode.CONFLICT, "Plan is not ready to execute")

        workflow_id = record.workflow_id
        if workflow_id is None:
            workflow = await self._workflows.create(
                user_id,
                WorkflowCreate(
                    title=(plan.goal or "Planned task")[:200],
                    description=plan.explanation[:2_000],
                    plan=plan,
                ),
            )
            async with self._db.transaction() as conn:
                claimed = await plan_drafts.claim_workflow(conn, user_id, draft_id, workflow.id)
            if claimed is None:
                # A concurrent execute won: drop our duplicate workflow.
                await self._workflows.cancel(user_id, workflow.id)
                async with self._db.connection() as conn:
                    workflow_id = await plan_drafts.workflow_of(conn, user_id, draft_id)
            else:
                workflow_id = claimed
        if workflow_id is None:
            raise ApiError(409, ErrorCode.CONFLICT, "Plan is already being executed")

        execution = await self._workflows.start(user_id, workflow_id)
        async with self._db.transaction() as conn:
            await plan_drafts.update(conn, user_id, draft_id, status="executed")
        return PlanExecutionResponse(workflow_id=workflow_id, execution=execution)
