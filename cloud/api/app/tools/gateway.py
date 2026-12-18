"""Central tool execution gateway.

Implemented lifecycle order:

1. registry lookup (unknown tool -> error; nothing is stored)
2. strict argument validation (invalid -> error; nothing is stored)
3. canonical argument hash
4. enabled/availability check (terminal record + audit)
5. permission evaluation **inside the gateway** (terminal record + audit on
   deny / approval-required)
6. idempotency requirement and claim
7. durable per-tool rate limit (counted from execution records)
8. execution with a hard timeout
9. final record + append-only audit row (success or normalized failure)

The gateway never reports success before the executor returned a result that
validates against the declared output schema.
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import asyncpg
from pydantic import ValidationError

from app.config import Settings
from app.db import Database
from app.repositories import approvals, tool_audit, tool_execution_records, tool_permissions
from app.tools.base import (
    ToolContext,
    ToolDefinition,
    ToolExecutionFailure,
    ToolExecutionStatus,
    ToolFailureCategory,
    ToolPermissionDecision,
)
from app.tools.errors import ToolErrorCode, ToolExecutionError
from app.tools.hashing import argument_hash
from app.tools.permissions import PermissionOutcome, evaluate_permission
from app.tools.registry import ToolNotFound, ToolRegistry

logger = logging.getLogger("blitz.tools")

_FAILURE_CODE = {
    ToolFailureCategory.TEMPORARY: ToolErrorCode.TEMPORARY_FAILURE,
    ToolFailureCategory.PERMANENT: ToolErrorCode.PERMANENT_FAILURE,
    ToolFailureCategory.AMBIGUOUS: ToolErrorCode.AMBIGUOUS_OUTCOME,
}


@dataclass(frozen=True)
class ToolExecutionOutcome:
    execution_id: UUID
    tool_id: str
    output: dict[str, Any]
    duration_ms: int | None
    replayed: bool


@dataclass(frozen=True)
class _PendingExecution:
    execution_id: UUID
    request_id: UUID
    user_id: UUID
    definition: ToolDefinition
    argument_hash: str
    permission_decision: ToolPermissionDecision
    approval_required: bool
    started_at: datetime


class ToolGateway:
    def __init__(self, *, registry: ToolRegistry, db: Database, settings: Settings) -> None:
        self._registry = registry
        self._db = db
        self._settings = settings

    # -- public API --------------------------------------------------------

    async def execute(
        self,
        *,
        user_id: UUID,
        tool_id: str,
        raw_arguments: dict[str, Any],
        idempotency_key: str | None = None,
        approval_id: UUID | None = None,
    ) -> ToolExecutionOutcome:
        request_id = uuid.uuid4()

        try:
            registered = self._registry.resolve(tool_id)
        except ToolNotFound as exc:
            raise ToolExecutionError(ToolErrorCode.UNKNOWN_TOOL, "Unknown tool") from exc
        definition = registered.definition

        if idempotency_key is not None and not (1 <= len(idempotency_key) <= 100):
            raise ToolExecutionError(
                ToolErrorCode.INVALID_ARGUMENTS, "Invalid Idempotency-Key header"
            )

        try:
            arguments = definition.input_model.model_validate(raw_arguments)
        except ValidationError as exc:
            # Never echo the rejected values.
            raise ToolExecutionError(
                ToolErrorCode.INVALID_ARGUMENTS,
                "Tool arguments are invalid",
                details=[
                    {
                        "loc": list(error.get("loc", [])),
                        "type": error.get("type", ""),
                        "msg": error.get("msg", ""),
                    }
                    for error in exc.errors()
                ],
            ) from exc

        digest = argument_hash(arguments.model_dump(mode="json"))

        if not definition.enabled:
            await self._record_terminal(
                user_id=user_id,
                request_id=request_id,
                definition=definition,
                digest=digest,
                permission_decision=ToolPermissionDecision.DENIED,
                approval_required=False,
                status=ToolExecutionStatus.DENIED,
                error_category=ToolErrorCode.TOOL_DISABLED.value,
            )
            raise ToolExecutionError(ToolErrorCode.TOOL_DISABLED, "This tool is disabled")

        async with self._db.connection() as conn:
            permission_record = await tool_permissions.get(conn, user_id, tool_id)
        permission = evaluate_permission(definition, permission_record, now=datetime.now(UTC))

        if permission.decision in (
            ToolPermissionDecision.DENIED,
            ToolPermissionDecision.NOT_GRANTED,
        ):
            await self._record_terminal(
                user_id=user_id,
                request_id=request_id,
                definition=definition,
                digest=digest,
                permission_decision=permission.decision,
                approval_required=False,
                status=ToolExecutionStatus.DENIED,
                error_category=ToolErrorCode.PERMISSION_DENIED.value,
            )
            raise ToolExecutionError(
                ToolErrorCode.PERMISSION_DENIED,
                "You do not have permission to use this tool",
            )

        if permission.decision is ToolPermissionDecision.APPROVAL_REQUIRED:
            granted = False
            if approval_id is not None:
                # Single-use consumption bound to user + exact argument hash.
                async with self._db.connection() as conn:
                    granted = await approvals.consume(
                        conn, user_id, approval_id, argument_hash=digest
                    )
            if not granted:
                await self._record_terminal(
                    user_id=user_id,
                    request_id=request_id,
                    definition=definition,
                    digest=digest,
                    permission_decision=permission.decision,
                    approval_required=True,
                    status=ToolExecutionStatus.APPROVAL_REQUIRED,
                    error_category=ToolErrorCode.APPROVAL_REQUIRED.value,
                )
                raise ToolExecutionError(
                    ToolErrorCode.APPROVAL_REQUIRED,
                    "This tool requires human approval",
                )

        if definition.idempotency.value == "required" and not idempotency_key:
            raise ToolExecutionError(
                ToolErrorCode.IDEMPOTENCY_KEY_REQUIRED,
                "An Idempotency-Key header is required for this tool",
            )

        if definition.rate_limit_per_minute is not None:
            since = datetime.now(UTC) - timedelta(minutes=1)
            async with self._db.connection() as conn:
                recent = await tool_execution_records.count_recent(
                    conn, user_id, tool_id, since=since
                )
            if recent >= definition.rate_limit_per_minute:
                await self._record_terminal(
                    user_id=user_id,
                    request_id=request_id,
                    definition=definition,
                    digest=digest,
                    permission_decision=permission.decision,
                    approval_required=False,
                    status=ToolExecutionStatus.RATE_LIMITED,
                    error_category=ToolErrorCode.RATE_LIMITED.value,
                )
                raise ToolExecutionError(
                    ToolErrorCode.RATE_LIMITED,
                    "Too many executions of this tool; try again later",
                    retryable=True,
                )

        pending = await self._claim_execution(
            user_id=user_id,
            request_id=request_id,
            definition=definition,
            digest=digest,
            permission=permission,
            idempotency_key=idempotency_key,
        )
        if isinstance(pending, ToolExecutionOutcome):
            return pending

        return await self._execute(registered.executor, pending, arguments)

    # -- execution ---------------------------------------------------------

    async def _execute(
        self, executor, pending: _PendingExecution, arguments
    ) -> ToolExecutionOutcome:
        context = ToolContext(user_id=pending.user_id, db=self._db, settings=self._settings)
        started = time.perf_counter()
        try:
            raw_result = await asyncio.wait_for(
                executor(context, arguments),
                timeout=pending.definition.timeout_seconds,
            )
        except TimeoutError:
            duration = self._elapsed_ms(started)
            await self._finalize(
                pending,
                status=ToolExecutionStatus.TIMED_OUT,
                error_category=ToolErrorCode.TIMEOUT.value,
                duration_ms=duration,
            )
            raise ToolExecutionError(
                ToolErrorCode.TIMEOUT, "Tool execution timed out", retryable=True
            ) from None
        except ToolExecutionFailure as exc:
            duration = self._elapsed_ms(started)
            code = _FAILURE_CODE[exc.category]
            status = (
                ToolExecutionStatus.AMBIGUOUS
                if exc.category is ToolFailureCategory.AMBIGUOUS
                else ToolExecutionStatus.FAILED
            )
            await self._finalize(
                pending,
                status=status,
                error_category=code.value,
                duration_ms=duration,
            )
            raise ToolExecutionError(
                code,
                exc.safe_message,
                retryable=exc.category is ToolFailureCategory.TEMPORARY,
            ) from exc
        except Exception:
            duration = self._elapsed_ms(started)
            logger.exception(
                "tool executor crashed tool_id=%s execution_id=%s",
                pending.definition.tool_id,
                pending.execution_id,
            )
            await self._finalize(
                pending,
                status=ToolExecutionStatus.FAILED,
                error_category=ToolErrorCode.PERMANENT_FAILURE.value,
                duration_ms=duration,
            )
            raise ToolExecutionError(
                ToolErrorCode.PERMANENT_FAILURE, "Tool execution failed"
            ) from None

        try:
            output = pending.definition.output_model.model_validate(raw_result.output)
        except ValidationError:
            duration = self._elapsed_ms(started)
            logger.error(
                "tool returned invalid output tool_id=%s execution_id=%s",
                pending.definition.tool_id,
                pending.execution_id,
            )
            await self._finalize(
                pending,
                status=ToolExecutionStatus.FAILED,
                error_category=ToolErrorCode.PERMANENT_FAILURE.value,
                duration_ms=duration,
            )
            raise ToolExecutionError(
                ToolErrorCode.PERMANENT_FAILURE, "Tool returned an invalid result"
            ) from None

        duration = self._elapsed_ms(started)
        payload = output.model_dump(mode="json")
        await self._finalize(
            pending,
            status=ToolExecutionStatus.SUCCEEDED,
            error_category=None,
            result=payload,
            result_metadata=raw_result.metadata,
            duration_ms=duration,
        )
        return ToolExecutionOutcome(
            execution_id=pending.execution_id,
            tool_id=pending.definition.tool_id,
            output=payload,
            duration_ms=duration,
            replayed=False,
        )

    # -- persistence helpers ----------------------------------------------

    async def _claim_execution(
        self,
        *,
        user_id: UUID,
        request_id: UUID,
        definition: ToolDefinition,
        digest: str,
        permission: PermissionOutcome,
        idempotency_key: str | None,
    ) -> _PendingExecution | ToolExecutionOutcome:
        if idempotency_key is not None:
            async with self._db.connection() as conn:
                existing = await tool_execution_records.get_by_idempotency_key(
                    conn, user_id, idempotency_key
                )
            if existing is not None:
                return self._replay(existing)

        started_at = datetime.now(UTC)
        try:
            async with self._db.connection() as conn:
                execution_id = await tool_execution_records.create(
                    conn,
                    user_id=user_id,
                    request_id=request_id,
                    tool_id=definition.tool_id,
                    tool_version=definition.version,
                    idempotency_key=idempotency_key,
                    argument_hash=digest,
                    permission_decision=permission.decision.value,
                    approval_required=permission.approval_required,
                    status=ToolExecutionStatus.RUNNING.value,
                    started_at=started_at,
                )
        except asyncpg.UniqueViolationError:
            # Lost a race on the idempotency key: report the winner's state.
            async with self._db.connection() as conn:
                existing = await tool_execution_records.get_by_idempotency_key(
                    conn, user_id, idempotency_key
                )
            if existing is None:  # pragma: no cover - invariant
                raise
            return self._replay(existing)

        return _PendingExecution(
            execution_id=execution_id,
            request_id=request_id,
            user_id=user_id,
            definition=definition,
            argument_hash=digest,
            permission_decision=permission.decision,
            approval_required=permission.approval_required,
            started_at=started_at,
        )

    def _replay(self, record) -> ToolExecutionOutcome:
        if record.status == ToolExecutionStatus.SUCCEEDED.value:
            return ToolExecutionOutcome(
                execution_id=record.id,
                tool_id=record.tool_id,
                output=record.result or {},
                duration_ms=record.duration_ms,
                replayed=True,
            )
        if record.status == ToolExecutionStatus.RUNNING.value:
            raise ToolExecutionError(
                ToolErrorCode.AMBIGUOUS_OUTCOME,
                "A previous request with this idempotency key is still running",
            )
        raise ToolExecutionError(
            ToolErrorCode.IDEMPOTENCY_CONFLICT,
            "The previous request with this idempotency key did not succeed; retry with a new key",
        )

    async def _record_terminal(
        self,
        *,
        user_id: UUID,
        request_id: UUID,
        definition: ToolDefinition,
        digest: str,
        permission_decision: ToolPermissionDecision,
        approval_required: bool,
        status: ToolExecutionStatus,
        error_category: str,
    ) -> None:
        now = datetime.now(UTC)
        async with self._db.transaction() as conn:
            execution_id = await tool_execution_records.create(
                conn,
                user_id=user_id,
                request_id=request_id,
                tool_id=definition.tool_id,
                tool_version=definition.version,
                idempotency_key=None,
                argument_hash=digest,
                permission_decision=permission_decision.value,
                approval_required=approval_required,
                status=status.value,
                error_category=error_category,
                started_at=now,
                finished_at=now,
                duration_ms=0,
            )
            await tool_audit.append(
                conn,
                user_id=user_id,
                execution_id=execution_id,
                request_id=request_id,
                tool_id=definition.tool_id,
                tool_version=definition.version,
                argument_hash=digest,
                permission_decision=permission_decision.value,
                approval_required=approval_required,
                status=status.value,
                error_category=error_category,
                started_at=now,
                finished_at=now,
                duration_ms=0,
            )

    async def _finalize(
        self,
        pending: _PendingExecution,
        *,
        status: ToolExecutionStatus,
        error_category: str | None,
        result: dict[str, Any] | None = None,
        result_metadata: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> None:
        finished_at = datetime.now(UTC)
        async with self._db.transaction() as conn:
            updated = await tool_execution_records.finalize(
                conn,
                pending.execution_id,
                user_id=pending.user_id,
                status=status.value,
                error_category=error_category,
                result=result,
                result_metadata=result_metadata,
                duration_ms=duration_ms,
                finished_at=finished_at,
            )
            if not updated:
                logger.error(
                    "execution record was not running anymore execution_id=%s",
                    pending.execution_id,
                )
            await tool_audit.append(
                conn,
                user_id=pending.user_id,
                execution_id=pending.execution_id,
                request_id=pending.request_id,
                tool_id=pending.definition.tool_id,
                tool_version=pending.definition.version,
                argument_hash=pending.argument_hash,
                permission_decision=pending.permission_decision.value,
                approval_required=pending.approval_required,
                status=status.value,
                error_category=error_category,
                started_at=pending.started_at,
                finished_at=finished_at,
                duration_ms=duration_ms,
                result_metadata=result_metadata,
            )

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return int((time.perf_counter() - started) * 1000)
