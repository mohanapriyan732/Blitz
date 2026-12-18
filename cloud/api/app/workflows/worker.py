"""Durable workflow worker.

One invocation claims one workflow execution, creates (or recovers) at most
one step attempt, executes it through the M4A ToolGateway, persists the
outcome, and exits. All coordination is in PostgreSQL: ``FOR UPDATE SKIP
LOCKED`` claims, fenced leases, and per-attempt records. No in-memory queue or
timer is authoritative.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.config import Settings
from app.db import Database
from app.repositories import (
    approvals,
    tool_execution_records,
    workflow_executions,
    workflows,
)
from app.repositories.workflow_executions import (
    StepExecutionRecord,
    WorkflowExecutionRecord,
)
from app.repositories.workflows import WorkflowRecord, WorkflowStepRecord
from app.tools.base import IdempotencyMode
from app.tools.errors import ToolExecutionError
from app.tools.gateway import ToolExecutionOutcome, ToolGateway
from app.tools.registry import ToolNotFound, ToolRegistry
from app.workflows.errors import (
    AMBIGUOUS_CATEGORIES,
    RETRYABLE,
    WorkflowErrorCategory,
    backoff_delay,
    classify_tool_error,
)
from app.workflows.state import (
    ExecutionStatus,
    StepStatus,
    WorkflowStatus,
)

logger = logging.getLogger("blitz.workflows.worker")


@dataclass(frozen=True)
class TickResult:
    claimed: bool
    recovered: int = 0
    workflow_execution_id: UUID | None = None
    step_id: UUID | None = None
    action: str = "idle"
    tool_status: str | None = None


@dataclass(frozen=True)
class _Claim:
    execution: WorkflowExecutionRecord
    workflow: WorkflowRecord
    step: WorkflowStepRecord
    step_execution: StepExecutionRecord
    approval_id: UUID | None


class WorkflowWorker:
    def __init__(
        self,
        *,
        db: Database,
        gateway: ToolGateway,
        registry: ToolRegistry,
        settings: Settings,
        notifier=None,
    ) -> None:
        self._db = db
        self._gateway = gateway
        self._registry = registry
        self._settings = settings
        self._notifier = notifier

    async def _notify(self, *args, **kwargs) -> None:
        if self._notifier is None:
            return
        try:
            await self._notifier.emit(*args, **kwargs)
        except Exception:
            logger.warning("workflow notification failed")

    # -- entry point --------------------------------------------------------

    async def tick(self, worker_id: str) -> TickResult:
        recovered = await self.recover_expired_leases(limit=self._settings.workflow_recovery_limit)
        async with self._db.connection() as conn:
            await approvals.expire_stale(conn)

        claim = await self._claim(worker_id)
        if claim is None:
            return TickResult(claimed=False, recovered=recovered)
        action, tool_status = await self._execute_claim(claim)
        return TickResult(
            claimed=True,
            recovered=recovered,
            workflow_execution_id=claim.execution.id,
            step_id=claim.step.id,
            action=action,
            tool_status=tool_status,
        )

    # -- claim --------------------------------------------------------------

    async def _claim(self, worker_id: str) -> _Claim | None:
        async with self._db.transaction() as conn:
            execution = await workflow_executions.claim_next(
                conn, worker_id, lease_seconds=self._settings.workflow_lease_seconds
            )
            if execution is None:
                return None
            workflow = await workflows.get(conn, execution.user_id, execution.workflow_id)
            if workflow is None or workflow.status in (
                WorkflowStatus.PAUSED.value,
                WorkflowStatus.CANCELLED.value,
                WorkflowStatus.COMPLETED.value,
                WorkflowStatus.FAILED.value,
            ):
                await workflow_executions.release(conn, execution.id, execution.lease_token)
                return None

            step = await workflows.next_eligible_step(
                conn, execution.user_id, execution.workflow_id
            )
            if step is None:
                await self._settle_without_step(conn, execution, workflow)
                return None

            approval_id = None
            if step.requires_approval:
                latest = await approvals.get_latest_for_step(conn, execution.user_id, step.id)
                if latest is None:
                    latest = await approvals.create(
                        conn,
                        user_id=execution.user_id,
                        workflow_id=execution.workflow_id,
                        workflow_execution_id=execution.id,
                        workflow_step_id=step.id,
                        step_execution_id=None,
                        tool_id=step.tool_id,
                        tool_version=step.tool_version,
                        argument_hash=step.argument_hash,
                        action_summary=f"Run {step.tool_id}",
                        expires_at=datetime.now(UTC)
                        + timedelta(seconds=self._settings.approval_ttl_seconds),
                    )
                if latest.status == "pending":
                    await workflows.set_step_status(
                        conn,
                        execution.user_id,
                        step.id,
                        StepStatus.WAITING_APPROVAL.value,
                        expected=(StepStatus.READY.value, StepStatus.RETRY_WAIT.value),
                    )
                    await workflow_executions.release_with_status(
                        conn,
                        execution.id,
                        execution.lease_token,
                        ExecutionStatus.WAITING_APPROVAL.value,
                    )
                    await workflows.set_status(
                        conn,
                        execution.user_id,
                        execution.workflow_id,
                        WorkflowStatus.PENDING_APPROVAL.value,
                        expected=(WorkflowStatus.RUNNING.value,),
                    )
                    await self._notify(
                        execution.user_id,
                        "approval_required",
                        "Approval required",
                        f"Workflow step {step.sequence_number} needs your approval.",
                        event_key=f"approval_required:{latest.id}",
                        workflow_id=execution.workflow_id,
                        workflow_execution_id=execution.id,
                        approval_id=latest.id,
                    )
                    return None
                if latest.status != "approved":
                    await workflows.fail_step(
                        conn,
                        execution.user_id,
                        step.id,
                        f"APPROVAL_{latest.status.upper()}",
                    )
                    await self._fail_execution(
                        conn, execution, workflow, reason=f"APPROVAL_{latest.status.upper()}"
                    )
                    return None
                approval_id = latest.id

            attempt = step.attempt_count + 1
            if attempt > step.max_attempts:
                await workflows.fail_step(
                    conn,
                    execution.user_id,
                    step.id,
                    WorkflowErrorCategory.PERMANENT.value,
                )
                await self._fail_execution(conn, execution, workflow, reason="RETRIES_EXHAUSTED")
                return None

            begun = await workflows.begin_step(conn, execution.user_id, step.id)
            if begun is None:
                await workflow_executions.release(conn, execution.id, execution.lease_token)
                return None

            now = datetime.now(UTC)
            lease_seconds = self._settings.workflow_lease_seconds
            try:
                definition = self._registry.resolve(step.tool_id).definition
                lease_seconds = max(60, int(definition.timeout_seconds) + 120)
            except ToolNotFound:
                pass
            step_execution = await workflow_executions.create_step_execution(
                conn,
                workflow_execution_id=execution.id,
                workflow_step_id=step.id,
                user_id=execution.user_id,
                attempt_number=attempt,
                idempotency_key=f"wf:{execution.id}:{step.id}:{attempt}",
                lease_owner=worker_id,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
            )
            if approval_id is not None:
                await approvals.attach_step_execution(conn, approval_id, step_execution.id)
            await workflow_executions.extend_lease(
                conn, execution.id, execution.lease_token, seconds=lease_seconds
            )
            await workflow_executions.update_checkpoint(
                conn,
                execution.id,
                checkpoint={
                    **execution.checkpoint,
                    "current_step": step.sequence_number,
                },
                current_step_sequence=step.sequence_number,
            )
            return _Claim(
                execution=execution,
                workflow=workflow,
                step=step,
                step_execution=step_execution,
                approval_id=approval_id,
            )

    # -- execution ----------------------------------------------------------

    async def _execute_claim(self, claim: _Claim) -> tuple[str, str | None]:
        try:
            outcome = await self._gateway.execute(
                user_id=claim.execution.user_id,
                tool_id=claim.step.tool_id,
                raw_arguments=claim.step.arguments,
                idempotency_key=claim.step_execution.idempotency_key,
                approval_id=claim.approval_id,
            )
        except ToolExecutionError as exc:
            return await self._handle_tool_error(claim, exc)
        return await self._handle_success(claim, outcome)

    async def _handle_success(
        self, claim: _Claim, outcome: ToolExecutionOutcome
    ) -> tuple[str, str]:
        async with self._db.transaction() as conn:
            completed = await workflow_executions.complete_step_execution(
                conn,
                claim.step_execution.id,
                claim.step_execution.lease_token,
                tool_execution_id=outcome.execution_id,
                result_metadata={"replayed": outcome.replayed},
            )
            if not completed:
                logger.warning(
                    "stale worker completion discarded execution_id=%s",
                    claim.execution.id,
                )
                return "stale", "succeeded"
            await workflows.complete_step(conn, claim.execution.user_id, claim.step.id)
            await workflows.mark_dependents_ready(
                conn, claim.execution.user_id, claim.execution.workflow_id
            )
            action = await self._settle_after_step(conn, claim)
        if action == "workflow_completed":
            await self._notify(
                claim.execution.user_id,
                "workflow_completed",
                "Workflow completed",
                "Your workflow finished successfully.",
                event_key=f"workflow_completed:{claim.execution.id}",
                workflow_id=claim.workflow.id,
                workflow_execution_id=claim.execution.id,
            )
        return action, "succeeded"

    async def _handle_tool_error(self, claim: _Claim, exc: ToolExecutionError) -> tuple[str, str]:
        category = classify_tool_error(exc)
        try:
            definition = self._registry.resolve(claim.step.tool_id).definition
            idempotent = definition.idempotency is not IdempotencyMode.NONE
        except ToolNotFound:
            idempotent = False
        ambiguous = category in AMBIGUOUS_CATEGORIES
        can_retry = (
            category in RETRYABLE
            and (not ambiguous or idempotent)
            and claim.step.attempt_count < claim.step.max_attempts
        )

        async with self._db.transaction() as conn:
            fenced = await workflow_executions.fail_step_execution(
                conn,
                claim.step_execution.id,
                claim.step_execution.lease_token,
                error_category=category.value,
            )
            if not fenced:
                return "stale", "failed"
            if can_retry:
                await workflows.schedule_retry(
                    conn,
                    claim.execution.user_id,
                    claim.step.id,
                    next_retry_at=datetime.now(UTC)
                    + timedelta(seconds=backoff_delay(claim.step.attempt_count)),
                    error_category=category.value,
                )
                await workflow_executions.increment_retry(conn, claim.execution.id)
                await workflow_executions.release(
                    conn, claim.execution.id, claim.execution.lease_token
                )
                return "retry_scheduled", "failed"
            await workflows.fail_step(conn, claim.execution.user_id, claim.step.id, category.value)
            await self._fail_execution(conn, claim.execution, claim.workflow, reason=category.value)
        await self._notify(
            claim.execution.user_id,
            "workflow_failed",
            "Workflow failed",
            "A workflow step could not be completed.",
            event_key=f"workflow_failed:{claim.execution.id}",
            workflow_id=claim.workflow.id,
            workflow_execution_id=claim.execution.id,
        )
        return "workflow_failed", "failed"

    async def _finalize_failure(self, claim: _Claim, category: str, *, retry: bool) -> None:
        async with self._db.transaction() as conn:
            await workflow_executions.fail_step_execution(
                conn,
                claim.step_execution.id,
                claim.step_execution.lease_token,
                error_category=category,
            )
            if retry and claim.step.attempt_count < claim.step.max_attempts:
                await workflows.schedule_retry(
                    conn,
                    claim.execution.user_id,
                    claim.step.id,
                    next_retry_at=datetime.now(UTC),
                    error_category=category,
                )
                await workflow_executions.release(
                    conn, claim.execution.id, claim.execution.lease_token
                )
            else:
                await workflows.fail_step(conn, claim.execution.user_id, claim.step.id, category)
                await self._fail_execution(conn, claim.execution, claim.workflow, reason=category)

    # -- settlement ---------------------------------------------------------

    async def _settle_without_step(self, conn, execution, workflow) -> None:
        counts = await workflows.status_counts(conn, execution.user_id, execution.workflow_id)
        remaining = sum(count for status, count in counts.items() if status != "completed")
        if remaining == 0:
            await workflow_executions.finish(
                conn, execution.id, execution.lease_token, ExecutionStatus.COMPLETED.value
            )
            await workflows.set_status(
                conn, execution.user_id, execution.workflow_id, WorkflowStatus.COMPLETED.value
            )
        elif counts.get("waiting_approval"):
            await workflow_executions.release_with_status(
                conn, execution.id, execution.lease_token, ExecutionStatus.WAITING_APPROVAL.value
            )
            await workflows.set_status(
                conn,
                execution.user_id,
                execution.workflow_id,
                WorkflowStatus.PENDING_APPROVAL.value,
            )
        elif counts.get("failed"):
            await self._fail_execution(conn, execution, workflow, reason="STEP_FAILED")
        else:
            await workflow_executions.release(conn, execution.id, execution.lease_token)

    async def _settle_after_step(self, conn, claim: _Claim) -> str:
        workflow = await workflows.get(conn, claim.execution.user_id, claim.execution.workflow_id)
        counts = await workflows.status_counts(
            conn, claim.execution.user_id, claim.execution.workflow_id
        )
        remaining = sum(count for status, count in counts.items() if status != "completed")
        if (
            remaining == 0
            and workflow is not None
            and workflow.status
            not in (
                WorkflowStatus.CANCELLED.value,
                WorkflowStatus.PAUSED.value,
            )
        ):
            await workflow_executions.finish(
                conn,
                claim.execution.id,
                claim.execution.lease_token,
                ExecutionStatus.COMPLETED.value,
            )
            await workflows.set_status(
                conn,
                claim.execution.user_id,
                claim.execution.workflow_id,
                WorkflowStatus.COMPLETED.value,
            )
            return "workflow_completed"
        await workflow_executions.release(conn, claim.execution.id, claim.execution.lease_token)
        return "step_completed"

    async def _fail_execution(self, conn, execution, workflow, *, reason: str) -> None:
        await workflows.cancel_open_steps(conn, execution.user_id, execution.workflow_id)
        await workflow_executions.finish(
            conn,
            execution.id,
            execution.lease_token,
            ExecutionStatus.FAILED.value,
            failure={"reason": reason, "at": datetime.now(UTC).isoformat()},
        )
        if workflow.status not in (
            WorkflowStatus.CANCELLED.value,
            WorkflowStatus.COMPLETED.value,
            WorkflowStatus.FAILED.value,
        ):
            await workflows.set_status(
                conn,
                execution.user_id,
                execution.workflow_id,
                WorkflowStatus.FAILED.value,
            )

    # -- recovery -----------------------------------------------------------

    async def recover_expired_leases(self, *, limit: int) -> int:
        async with self._db.transaction() as conn:
            attempts = await workflow_executions.find_expired_step_executions(conn, limit)
            for attempt in attempts:
                await self._recover_attempt(conn, attempt)
        return len(attempts)

    async def _recover_attempt(self, conn, attempt: StepExecutionRecord) -> None:
        step = await workflows.get_step(conn, attempt.user_id, attempt.workflow_step_id)
        execution = await workflow_executions.get_for_update(
            conn, attempt.user_id, attempt.workflow_execution_id
        )
        if step is None or execution is None:
            await workflow_executions.fail_step_execution(
                conn,
                attempt.id,
                attempt.lease_token,
                error_category=WorkflowErrorCategory.RESOURCE_UNAVAILABLE.value,
            )
            return
        if execution.lease_expires_at is not None and execution.lease_expires_at > datetime.now(
            UTC
        ):
            # A newer worker owns this run. Retire only the stale attempt; never
            # advance or clear state under a live lease.
            await workflow_executions.fail_step_execution(
                conn,
                attempt.id,
                attempt.lease_token,
                error_category=WorkflowErrorCategory.AMBIGUOUS.value,
            )
            return
        workflow = await workflows.get(conn, attempt.user_id, step.workflow_id)
        if workflow is None:
            return

        if workflow.status == WorkflowStatus.CANCELLED.value:
            await workflow_executions.fail_step_execution(
                conn, attempt.id, attempt.lease_token, error_category="WORKFLOW_CANCELLED"
            )
            await workflow_executions.clear_expired_lease(conn, execution.id)
            return

        tool_record = await tool_execution_records.get_by_idempotency_key(
            conn, attempt.user_id, attempt.idempotency_key
        )
        try:
            definition = self._registry.resolve(step.tool_id).definition
            idempotent = definition.idempotency is not IdempotencyMode.NONE
        except ToolNotFound:
            idempotent = False

        if tool_record is not None and tool_record.status == "succeeded":
            completed = await workflow_executions.complete_step_execution(
                conn,
                attempt.id,
                attempt.lease_token,
                tool_execution_id=tool_record.id,
                result_metadata={"recovered": True},
            )
            if completed:
                await workflows.complete_step(conn, attempt.user_id, step.id)
                await workflows.mark_dependents_ready(conn, attempt.user_id, step.workflow_id)
                await self._settle_recovered(conn, execution)
            await workflow_executions.clear_expired_lease(conn, execution.id)
            return

        category = WorkflowErrorCategory.TRANSIENT
        retryable = True
        if tool_record is not None:
            if tool_record.status == "running":
                category = WorkflowErrorCategory.AMBIGUOUS
                retryable = False
            else:
                raw = tool_record.error_category
                category = (
                    WorkflowErrorCategory(raw)
                    if raw in set(WorkflowErrorCategory)
                    else WorkflowErrorCategory.PERMANENT
                )
                retryable = category in RETRYABLE

        can_retry = retryable and idempotent and step.attempt_count < step.max_attempts
        await workflow_executions.fail_step_execution(
            conn, attempt.id, attempt.lease_token, error_category=category.value
        )
        if can_retry:
            await workflows.schedule_retry(
                conn,
                attempt.user_id,
                step.id,
                next_retry_at=datetime.now(UTC)
                + timedelta(seconds=backoff_delay(step.attempt_count)),
                error_category=category.value,
            )
            await workflow_executions.increment_retry(conn, execution.id)
            await workflow_executions.clear_expired_lease(conn, execution.id)
        else:
            await workflows.fail_step(conn, attempt.user_id, step.id, category.value)
            await workflow_executions.clear_expired_lease(conn, execution.id)
            await workflows.cancel_open_steps(conn, attempt.user_id, step.workflow_id)
            await workflow_executions.set_status(
                conn, attempt.user_id, execution.id, ExecutionStatus.FAILED.value
            )
            await workflows.set_status(
                conn, attempt.user_id, step.workflow_id, WorkflowStatus.FAILED.value
            )

    async def _settle_recovered(self, conn, execution: WorkflowExecutionRecord) -> None:
        counts = await workflows.status_counts(conn, execution.user_id, execution.workflow_id)
        remaining = sum(count for status, count in counts.items() if status != "completed")
        if remaining == 0:
            await workflow_executions.finish(
                conn, execution.id, execution.lease_token, ExecutionStatus.COMPLETED.value
            )
            await workflows.set_status(
                conn, execution.user_id, execution.workflow_id, WorkflowStatus.COMPLETED.value
            )
        else:
            await workflow_executions.release(conn, execution.id, execution.lease_token)
