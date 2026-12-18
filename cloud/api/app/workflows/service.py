"""Workflow lifecycle: plan, persist, start, pause, resume, cancel.

Execution itself belongs to the worker; this service never calls a tool.
"""

import logging
from uuid import UUID

from app.contracts import (
    WorkflowCreate,
    WorkflowDetailResponse,
    WorkflowExecutionResponse,
    WorkflowPlanResponse,
    WorkflowResponse,
    WorkflowStepResponse,
)
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.repositories import approvals, workflow_executions, workflows
from app.workflows.planner import PlannerError, PlannerUnavailable, WorkflowPlanner
from app.workflows.state import (
    WORKFLOW_TRANSITIONS,
    ExecutionStatus,
    InvalidStateTransition,
    WorkflowStatus,
    ensure_transition,
)

logger = logging.getLogger("blitz.workflows.service")


def _workflow_response(workflow, *, steps=None) -> WorkflowResponse:
    step_count = len(steps) if steps is not None else len(workflow.plan.get("steps", []))
    return WorkflowResponse(
        id=workflow.id,
        title=workflow.title,
        description=workflow.description,
        status=workflow.status,
        goal=workflow.plan.get("goal", ""),
        step_count=step_count,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
    )


def _step_response(step) -> WorkflowStepResponse:
    return WorkflowStepResponse(
        id=step.id,
        sequence_number=step.sequence_number,
        tool_id=step.tool_id,
        tool_version=step.tool_version,
        status=step.status,
        requires_approval=step.requires_approval,
        attempt_count=step.attempt_count,
        max_attempts=step.max_attempts,
        next_retry_at=step.next_retry_at,
        last_error_category=step.last_error_category,
        argument_hash=step.argument_hash,
        depends_on=step.depends_on,
    )


def _execution_response(execution) -> WorkflowExecutionResponse:
    return WorkflowExecutionResponse(
        id=execution.id,
        workflow_id=execution.workflow_id,
        status=execution.status,
        current_step_sequence=execution.current_step_sequence,
        retry_count=execution.retry_count,
        failure=execution.failure,
        started_at=execution.started_at,
        finished_at=execution.finished_at,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
    )


class WorkflowService:
    def __init__(self, *, db: Database, planner: WorkflowPlanner | None) -> None:
        self._db = db
        self._planner = planner

    def _require_planner(self) -> WorkflowPlanner:
        if self._planner is None:
            raise ApiError(
                503,
                ErrorCode.SERVICE_UNAVAILABLE,
                "The AI planner is not configured.",
            )
        return self._planner

    async def plan(self, user_id: UUID, instruction: str) -> WorkflowPlanResponse:
        try:
            return await self._require_planner().propose(user_id, instruction)
        except PlannerUnavailable as exc:
            raise ApiError(503, ErrorCode.PROVIDER_UNAVAILABLE, str(exc)) from exc
        except PlannerError as exc:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, str(exc)) from exc

    async def create(self, user_id: UUID, payload: WorkflowCreate) -> WorkflowResponse:
        planner = self._require_planner()
        try:
            plan = await planner.revalidate(user_id, payload.plan)
        except PlannerError as exc:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, str(exc)) from exc
        async with self._db.transaction() as conn:
            workflow, steps = await workflows.create_with_steps(
                conn,
                user_id,
                title=payload.title,
                description=payload.description,
                plan=plan.model_dump(mode="json"),
                steps=[
                    {
                        "sequence_number": step.sequence,
                        "tool_id": step.tool_id,
                        "tool_version": step.tool_version,
                        "arguments": step.arguments,
                        "argument_hash": step.argument_hash,
                        "depends_on": step.depends_on,
                        "requires_approval": step.requires_approval,
                        "max_attempts": planner.max_attempts,
                    }
                    for step in plan.steps
                ],
            )
        return _workflow_response(workflow, steps=steps)

    async def list_workflows(
        self, user_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[WorkflowResponse], bool]:
        async with self._db.connection() as conn:
            records, has_more = await workflows.list_page(conn, user_id, limit=limit, offset=offset)
        return [_workflow_response(record) for record in records], has_more

    async def detail(self, user_id: UUID, workflow_id: UUID) -> WorkflowDetailResponse:
        async with self._db.connection() as conn:
            workflow = await workflows.get(conn, user_id, workflow_id)
            if workflow is None:
                raise not_found("Workflow")
            steps = await workflows.get_steps(conn, user_id, workflow_id)
        base = _workflow_response(workflow, steps=steps)
        return WorkflowDetailResponse(
            **base.model_dump(),
            steps=[_step_response(step) for step in steps],
        )

    async def start(self, user_id: UUID, workflow_id: UUID) -> WorkflowExecutionResponse:
        async with self._db.transaction() as conn:
            workflow = await workflows.get(conn, user_id, workflow_id)
            if workflow is None:
                raise not_found("Workflow")
            try:
                ensure_transition(
                    WorkflowStatus(workflow.status),
                    WorkflowStatus.RUNNING,
                    WORKFLOW_TRANSITIONS,
                    "workflow",
                )
            except InvalidStateTransition as exc:
                raise ApiError(
                    409, ErrorCode.CONFLICT, "Workflow cannot be started from its current state"
                ) from exc
            if await workflow_executions.get_active(conn, user_id, workflow_id) is not None:
                raise ApiError(409, ErrorCode.CONFLICT, "Workflow is already running")
            execution = await workflow_executions.create(conn, user_id, workflow_id)
            await workflows.set_status(
                conn,
                user_id,
                workflow_id,
                WorkflowStatus.RUNNING.value,
                expected=(workflow.status,),
            )
        return _execution_response(execution)

    async def _active_execution(self, conn, user_id, workflow_id):
        execution = await workflow_executions.get_active(conn, user_id, workflow_id)
        if execution is None:
            raise ApiError(409, ErrorCode.CONFLICT, "Workflow has no active execution")
        return execution

    async def pause(self, user_id: UUID, workflow_id: UUID) -> WorkflowExecutionResponse:
        async with self._db.transaction() as conn:
            workflow = await workflows.get(conn, user_id, workflow_id)
            if workflow is None:
                raise not_found("Workflow")
            if workflow.status not in (
                WorkflowStatus.RUNNING.value,
                WorkflowStatus.PENDING_APPROVAL.value,
            ):
                raise ApiError(409, ErrorCode.CONFLICT, "Workflow is not running")
            execution = await self._active_execution(conn, user_id, workflow_id)
            await workflows.set_status(
                conn,
                user_id,
                workflow_id,
                WorkflowStatus.PAUSED.value,
                expected=(workflow.status,),
            )
            await workflow_executions.set_status(
                conn,
                user_id,
                execution.id,
                ExecutionStatus.PAUSED.value,
                expected=(
                    ExecutionStatus.PENDING.value,
                    ExecutionStatus.RUNNING.value,
                    ExecutionStatus.WAITING_APPROVAL.value,
                ),
            )
        return _execution_response(await self._execution(user_id, execution.id))

    async def resume(self, user_id: UUID, workflow_id: UUID) -> WorkflowExecutionResponse:
        async with self._db.transaction() as conn:
            workflow = await workflows.get(conn, user_id, workflow_id)
            if workflow is None:
                raise not_found("Workflow")
            if workflow.status != WorkflowStatus.PAUSED.value:
                raise ApiError(409, ErrorCode.CONFLICT, "Workflow is not paused")
            execution = await self._active_execution(conn, user_id, workflow_id)
            await workflows.set_status(
                conn,
                user_id,
                workflow_id,
                WorkflowStatus.RUNNING.value,
                expected=(WorkflowStatus.PAUSED.value,),
            )
            await workflow_executions.set_status(
                conn,
                user_id,
                execution.id,
                ExecutionStatus.RUNNING.value,
                expected=(ExecutionStatus.PAUSED.value,),
            )
        return _execution_response(await self._execution(user_id, execution.id))

    async def cancel(self, user_id: UUID, workflow_id: UUID) -> None:
        async with self._db.transaction() as conn:
            workflow = await workflows.get(conn, user_id, workflow_id)
            if workflow is None:
                raise not_found("Workflow")
            if workflow.status in (
                WorkflowStatus.COMPLETED.value,
                WorkflowStatus.FAILED.value,
                WorkflowStatus.CANCELLED.value,
            ):
                raise ApiError(409, ErrorCode.CONFLICT, "Workflow already finished")
            await workflows.set_status(conn, user_id, workflow_id, WorkflowStatus.CANCELLED.value)
            await workflows.cancel_open_steps(conn, user_id, workflow_id)
            await approvals.cancel_for_workflow(conn, user_id, workflow_id)
            execution = await workflow_executions.get_active(conn, user_id, workflow_id)
            if execution is not None:
                await workflow_executions.cancel(conn, user_id, execution.id)

    async def executions(
        self, user_id: UUID, workflow_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[WorkflowExecutionResponse], bool]:
        async with self._db.connection() as conn:
            workflow = await workflows.get(conn, user_id, workflow_id)
            if workflow is None:
                raise not_found("Workflow")
            records, has_more = await workflow_executions.list_for_workflow(
                conn, user_id, workflow_id, limit=limit, offset=offset
            )
        return [_execution_response(record) for record in records], has_more

    async def _execution(self, user_id: UUID, execution_id: UUID):
        async with self._db.connection() as conn:
            execution = await workflow_executions.get(conn, user_id, execution_id)
        if execution is None:
            raise not_found("Workflow execution")
        return execution
