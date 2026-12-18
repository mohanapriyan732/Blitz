"""Human approval decisions.

Only the authenticated owner can decide. The LLM has no route here, and a
worker never approves its own action - approval state lives in PostgreSQL and
is consumed atomically by the worker.
"""

from uuid import UUID

from app.contracts import ApprovalResponse
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.repositories import approvals, workflow_executions, workflows
from app.workflows.state import ExecutionStatus, StepStatus, WorkflowStatus


def approval_response(record) -> ApprovalResponse:
    return ApprovalResponse(
        id=record.id,
        workflow_id=record.workflow_id,
        workflow_execution_id=record.workflow_execution_id,
        workflow_step_id=record.workflow_step_id,
        tool_id=record.tool_id,
        tool_version=record.tool_version,
        argument_hash=record.argument_hash,
        action_summary=record.action_summary,
        status=record.status,
        expires_at=record.expires_at,
        decided_by=record.decided_by,
        decided_at=record.decided_at,
        consumed_at=record.consumed_at,
        created_at=record.created_at,
    )


class ApprovalService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def list_pending(
        self, user_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[ApprovalResponse], bool]:
        async with self._db.connection() as conn:
            records, has_more = await approvals.list_pending(
                conn, user_id, limit=limit, offset=offset
            )
        return [approval_response(record) for record in records], has_more

    async def get(self, user_id: UUID, approval_id: UUID) -> ApprovalResponse:
        async with self._db.connection() as conn:
            record = await approvals.get(conn, user_id, approval_id)
        if record is None:
            raise not_found("Approval")
        return approval_response(record)

    async def decide(self, user_id: UUID, approval_id: UUID, *, approve: bool) -> ApprovalResponse:
        async with self._db.transaction() as conn:
            record = await approvals.get(conn, user_id, approval_id)
            if record is None:
                raise not_found("Approval")
            if record.status != "pending":
                raise ApiError(409, ErrorCode.CONFLICT, "Approval is no longer pending")

            decided = await approvals.decide(
                conn, user_id, approval_id, "approved" if approve else "denied"
            )
            if decided is None:
                raise ApiError(409, ErrorCode.CONFLICT, "Approval is no longer pending")

            if approve:
                step_ok = await workflows.set_step_status(
                    conn,
                    user_id,
                    decided.workflow_step_id,
                    StepStatus.READY.value,
                    expected=(StepStatus.WAITING_APPROVAL.value,),
                )
                execution_ok = await workflow_executions.set_status(
                    conn,
                    user_id,
                    decided.workflow_execution_id,
                    ExecutionStatus.RUNNING.value,
                    expected=(ExecutionStatus.WAITING_APPROVAL.value,),
                )
                if not (step_ok and execution_ok):
                    raise ApiError(
                        409, ErrorCode.CONFLICT, "Workflow is no longer waiting for this approval"
                    )
                await workflows.set_status(
                    conn,
                    user_id,
                    decided.workflow_id,
                    WorkflowStatus.RUNNING.value,
                    expected=(WorkflowStatus.PENDING_APPROVAL.value,),
                )
            else:
                await workflows.fail_step(
                    conn, user_id, decided.workflow_step_id, "APPROVAL_DENIED"
                )
                await workflows.cancel_open_steps(conn, user_id, decided.workflow_id)
                await workflow_executions.set_status(
                    conn,
                    user_id,
                    decided.workflow_execution_id,
                    ExecutionStatus.FAILED.value,
                )
                await workflows.set_status(
                    conn,
                    user_id,
                    decided.workflow_id,
                    WorkflowStatus.FAILED.value,
                    expected=(
                        WorkflowStatus.RUNNING.value,
                        WorkflowStatus.PENDING_APPROVAL.value,
                        WorkflowStatus.PAUSED.value,
                    ),
                )
        return approval_response(decided)
