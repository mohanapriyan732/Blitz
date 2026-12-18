"""Scheduler service: durable automations, misfire policy and atomic dispatch."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError

from app.config import Settings
from app.contracts import AutomationCreate, AutomationUpdate
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.repositories import (
    automations,
    scheduled_occurrences,
    workflow_executions,
    workflows,
)
from app.repositories.automations import AutomationRecord
from app.scheduling.recurrence import (
    Schedule,
    first_occurrence,
    next_occurrence_after,
    validate_timezone,
)
from app.services.notifications import NotificationService

logger = logging.getLogger("blitz.scheduling")


@dataclass(frozen=True)
class OccurrencePlan:
    occurrences: list[datetime]
    next_run_at: datetime | None
    skipped: int


def compute_occurrences(automation: AutomationRecord, *, now: datetime) -> OccurrencePlan:
    """Apply the documented misfire policy without unbounded catch-up."""
    schedule = Schedule.model_validate(automation.schedule)
    if schedule.freq == "once":
        intended = schedule.scheduled_at.astimezone(UTC)
        if intended <= now:
            return OccurrencePlan([intended], None, 0)
        return OccurrencePlan([], intended, 0)

    cursor = automation.next_run_at
    if cursor is None:
        return OccurrencePlan([], None, 0)

    if automation.misfire_policy == "coalesce":
        occurrences = [now] if cursor <= now else []
        after = now if cursor <= now else cursor
        return OccurrencePlan(
            occurrences, next_occurrence_after(after, schedule, automation.timezone), 0
        )

    if automation.misfire_policy == "skip":
        skipped = 0
        while cursor is not None and cursor <= now:
            cursor = next_occurrence_after(cursor, schedule, automation.timezone)
            skipped += 1
        return OccurrencePlan([], cursor, skipped)

    occurrences: list[datetime] = []
    while cursor is not None and cursor <= now and len(occurrences) < automation.max_catch_up:
        occurrences.append(cursor)
        cursor = next_occurrence_after(cursor, schedule, automation.timezone)
    skipped = 0
    while cursor is not None and cursor <= now:
        cursor = next_occurrence_after(cursor, schedule, automation.timezone)
        skipped += 1
    return OccurrencePlan(occurrences, cursor, skipped)


class SchedulerService:
    def __init__(self, *, db: Database, settings: Settings, notifier: NotificationService) -> None:
        self._db = db
        self._settings = settings
        self._notifier = notifier

    def _response(self, record: AutomationRecord):
        from app.contracts import AutomationResponse

        return AutomationResponse(
            id=record.id,
            workflow_id=record.workflow_id,
            title=record.title,
            description=record.description,
            kind=record.kind,
            schedule=record.schedule,
            timezone=record.timezone,
            status=record.status,
            misfire_policy=record.misfire_policy,
            max_catch_up=record.max_catch_up,
            next_run_at=record.next_run_at,
            last_run_at=record.last_run_at,
            ends_at=record.ends_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    @staticmethod
    def _parse_schedule(raw: dict) -> Schedule:
        try:
            return Schedule.model_validate(raw)
        except ValidationError as exc:
            fields = ", ".join(
                ".".join(str(part) for part in error["loc"]) or "schedule" for error in exc.errors()
            )
            raise ApiError(
                422,
                ErrorCode.VALIDATION_ERROR,
                f"Invalid schedule ({fields})",
            ) from exc

    async def create(self, user_id: UUID, payload: AutomationCreate):
        schedule = self._parse_schedule(payload.schedule)
        validate_timezone(payload.timezone)
        async with self._db.connection() as conn:
            if await workflows.get(conn, user_id, payload.workflow_id) is None:
                raise not_found("Workflow")
        next_run_at = (
            schedule.scheduled_at.astimezone(UTC)
            if schedule.freq == "once"
            else first_occurrence(schedule, payload.timezone)
        )
        if payload.ends_at is not None and next_run_at > payload.ends_at:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Schedule starts after ends_at")
        async with self._db.connection() as conn:
            record = await automations.create(
                conn,
                user_id,
                workflow_id=payload.workflow_id,
                title=payload.title,
                description=payload.description,
                kind="one_time" if schedule.freq == "once" else "recurring",
                schedule=schedule.to_dict(),
                timezone=payload.timezone,
                misfire_policy=payload.misfire_policy,
                max_catch_up=payload.max_catch_up,
                next_run_at=next_run_at,
                ends_at=payload.ends_at,
            )
        return self._response(record)

    async def list(self, user_id: UUID, *, limit: int, offset: int):
        async with self._db.connection() as conn:
            records, has_more = await automations.list_page(
                conn, user_id, limit=limit, offset=offset
            )
        return [self._response(record) for record in records], has_more

    async def get(self, user_id: UUID, automation_id: UUID):
        async with self._db.connection() as conn:
            record = await automations.get(conn, user_id, automation_id)
        if record is None:
            raise not_found("Automation")
        return self._response(record)

    async def pause(self, user_id: UUID, automation_id: UUID) -> None:
        await self._set_status(user_id, automation_id, "paused")

    async def resume(self, user_id: UUID, automation_id: UUID) -> None:
        await self._set_status(user_id, automation_id, "active")

    async def cancel(self, user_id: UUID, automation_id: UUID) -> None:
        await self._set_status(user_id, automation_id, "cancelled")

    async def _set_status(self, user_id: UUID, automation_id: UUID, status: str) -> None:
        async with self._db.connection() as conn:
            if await automations.get(conn, user_id, automation_id) is None:
                raise not_found("Automation")
            if not await automations.set_status(conn, user_id, automation_id, status):
                raise ApiError(409, ErrorCode.CONFLICT, "Automation already in that state")

    async def update(self, user_id: UUID, automation_id: UUID, payload: AutomationUpdate):
        schedule = self._parse_schedule(payload.schedule)
        validate_timezone(payload.timezone)
        next_run_at = (
            schedule.scheduled_at.astimezone(UTC)
            if schedule.freq == "once"
            else first_occurrence(schedule, payload.timezone)
        )
        async with self._db.connection() as conn:
            record = await automations.get(conn, user_id, automation_id)
            if record is None:
                raise not_found("Automation")
            if record.status not in ("active", "paused"):
                raise ApiError(409, ErrorCode.CONFLICT, "Automation cannot be edited")
            if not await automations.set_schedule(
                conn,
                user_id,
                automation_id,
                schedule=schedule.to_dict(),
                timezone=payload.timezone,
                misfire_policy=payload.misfire_policy,
                max_catch_up=payload.max_catch_up,
                next_run_at=next_run_at,
            ):
                raise ApiError(409, ErrorCode.CONFLICT, "Automation could not be updated")
        return await self.get(user_id, automation_id)

    async def occurrences(self, user_id: UUID, automation_id: UUID, *, limit: int, offset: int):
        from app.contracts import ScheduledOccurrenceResponse

        async with self._db.connection() as conn:
            if await automations.get(conn, user_id, automation_id) is None:
                raise not_found("Automation")
            records, has_more = await scheduled_occurrences.list_for_automation(
                conn, user_id, automation_id, limit=limit, offset=offset
            )
        items = [
            ScheduledOccurrenceResponse(
                id=record.id,
                automation_id=record.automation_id,
                occurrence_at=record.occurrence_at,
                status=record.status,
                workflow_execution_id=record.workflow_execution_id,
                created_at=record.created_at,
            )
            for record in records
        ]
        return items, has_more

    # -- dispatch -----------------------------------------------------------

    async def dispatch(self, *, worker_id: str) -> dict:
        """Claim due automations and create occurrences + workflow executions.

        One workflow execution per occurrence; everything is transactional.
        The M4B worker executes the steps later, one at a time.
        """
        from app.contracts import DispatchResponse

        async with self._db.connection() as conn:
            await scheduled_occurrences.expire_stale_claims(conn)

        result = DispatchResponse(claimed=0, dispatched=0, skipped=0, failed=0)
        async with self._db.transaction() as conn:
            claimed = await automations.claim_due(
                conn,
                limit=self._settings.dispatch_batch_size,
                lease_seconds=self._settings.workflow_lease_seconds,
            )
        result.claimed = len(claimed)

        for automation in claimed:
            try:
                dispatched = await self._dispatch_one(automation, worker_id=worker_id)
            except Exception:
                logger.exception("automation dispatch failed id=%s", automation.id)
                result.failed += 1
                async with self._db.transaction() as conn:
                    current_row = await automations.get(conn, automation.user_id, automation.id)
                    if current_row is None or current_row.status != "running":
                        continue  # cancelled/finished while dispatch was in flight
                    await automations.set_status(
                        conn,
                        automation.user_id,
                        automation.id,
                        "active",
                        expected="running",
                    )
                await self._notifier.emit(
                    automation.user_id,
                    "automation_failed",
                    "Automation failed",
                    f"Automation '{automation.title}' could not be dispatched.",
                    event_key=f"automation_failed:{automation.id}:{automation.next_run_at}",
                    automation_id=automation.id,
                )
                continue
            result.dispatched += dispatched
            if dispatched == 0:
                result.skipped += 1
        return result

    async def _dispatch_one(self, automation: AutomationRecord, *, worker_id: str) -> int:
        now = datetime.now(UTC)
        plan = compute_occurrences(automation, now=now)
        dispatched = 0

        for intended_at in plan.occurrences:
            async with self._db.transaction() as conn:
                current = await automations.get(conn, automation.user_id, automation.id)
                if current is None or current.status not in ("active", "running"):
                    continue
                if current.ends_at is not None and intended_at > current.ends_at:
                    await automations.mark_run(
                        conn,
                        automation.id,
                        last_run_at=now,
                        next_run_at=None,
                        status="expired",
                    )
                    continue
                occurrence = await scheduled_occurrences.insert(
                    conn,
                    user_id=automation.user_id,
                    automation_id=automation.id,
                    occurrence_at=intended_at,
                    status="pending",
                )
                if occurrence is None:
                    # Same occurrence was already handled: advance the cursor so
                    # a replay cannot re-claim the same due automation forever.
                    await automations.mark_run(
                        conn,
                        automation.id,
                        last_run_at=now,
                        next_run_at=plan.next_run_at,
                        status="active" if plan.next_run_at else "completed",
                    )
                    continue
                instance = await workflows.clone_workflow_instance(
                    conn, automation.user_id, automation.workflow_id
                )
                if instance is None:
                    raise RuntimeError("workflow template missing")
                execution = await workflow_executions.create(conn, automation.user_id, instance.id)
                await scheduled_occurrences.attach_execution(conn, occurrence.id, execution.id)
                next_run = None
                if plan.next_run_at is not None and (
                    current.ends_at is None or plan.next_run_at <= current.ends_at
                ):
                    next_run = plan.next_run_at
                await automations.mark_run(
                    conn,
                    automation.id,
                    last_run_at=now,
                    next_run_at=next_run,
                    status="active" if next_run else "completed",
                )
                dispatched += 1

            await self._notifier.emit(
                automation.user_id,
                "automation_executed",
                "Automation executed",
                f"Automation '{automation.title}' scheduled a workflow run.",
                event_key=f"automation_executed:{occurrence.id}",
                automation_id=automation.id,
                workflow_execution_id=execution.id,
            )

        if plan.skipped:
            async with self._db.transaction() as conn:
                await automations.mark_run(
                    conn,
                    automation.id,
                    last_run_at=now,
                    next_run_at=plan.next_run_at,
                    status="active" if plan.next_run_at else "completed",
                )
            await self._notifier.emit(
                automation.user_id,
                "automation_skipped",
                "Automation missed runs",
                f"Skipped {plan.skipped} missed occurrence(s) of '{automation.title}'.",
                event_key=f"automation_skipped:{automation.id}:{now.date().isoformat()}",
                automation_id=automation.id,
            )
        elif not plan.occurrences:
            async with self._db.transaction() as conn:
                await automations.mark_run(
                    conn,
                    automation.id,
                    last_run_at=now,
                    next_run_at=plan.next_run_at,
                    status="active" if plan.next_run_at else "completed",
                )
        return dispatched
