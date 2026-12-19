"""Project lifecycle and bounded autonomous progress.

A project is a durable task graph. Progress happens only through explicit user
actions or the signed, bounded project tick. Completion is never inferred: the
user verifies it against written criteria.
"""

import logging
from datetime import UTC, datetime
from uuid import UUID

from app.config import Settings
from app.contracts import (
    ProjectCreate,
    ProjectEventResponse,
    ProjectMilestoneCreate,
    ProjectMilestoneResponse,
    ProjectResponse,
    ProjectSummary,
    ProjectTaskCreate,
    ProjectTaskResponse,
    ProjectTickResponse,
    ProjectUpdate,
)
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.repositories import agent_runs, projects
from app.repositories.projects import ProjectRecord, TaskRecord

logger = logging.getLogger("blitz.projects")

_TERMINAL = {"completed", "cancelled"}
_BLOCKING = {"failed", "cancelled", "blocked"}


class ProjectService:
    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        orchestrator=None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._orchestrator = orchestrator

    # -- mapping ------------------------------------------------------------

    def _summary(self, tasks: list[TaskRecord]) -> ProjectSummary:
        total = len(tasks)
        completed = sum(1 for task in tasks if task.status == "completed")
        running = sum(1 for task in tasks if task.status == "running")
        blocked = sum(1 for task in tasks if task.status == "blocked")
        failed = sum(1 for task in tasks if task.status == "failed")
        waiting = sum(1 for task in tasks if task.status in ("waiting_approval", "waiting_input"))
        pending = sum(1 for task in tasks if task.status in ("pending", "ready"))
        next_task = next((task.title for task in tasks if task.status == "ready"), None)
        return ProjectSummary(
            total_tasks=total,
            completed_tasks=completed,
            running_tasks=running,
            blocked_tasks=blocked,
            failed_tasks=failed,
            waiting_tasks=waiting,
            pending_tasks=pending,
            progress_percent=round(100 * completed / total) if total else 0,
            next_task=next_task,
        )

    def _task_response(self, task: TaskRecord) -> ProjectTaskResponse:
        return ProjectTaskResponse(
            id=task.id,
            milestone_id=task.milestone_id,
            title=task.title,
            description=task.description,
            kind=task.kind,
            status=task.status,
            depends_on=task.depends_on,
            agent_run_id=task.agent_run_id,
            workflow_id=task.workflow_id,
            requires_approval=task.requires_approval,
            approved_at=task.approved_at,
            attempt_count=task.attempt_count,
            max_attempts=task.max_attempts,
            last_error=task.last_error,
            completion_note=task.completion_note,
            completed_at=task.completed_at,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )

    def _response(
        self,
        project: ProjectRecord,
        *,
        milestones=None,
        tasks: list[TaskRecord] | None = None,
        events=None,
        include_children: bool = True,
    ) -> ProjectResponse:
        task_list = tasks or []
        return ProjectResponse(
            id=project.id,
            title=project.title,
            goal=project.goal,
            constraints=project.constraints,
            status=project.status,
            completion_criteria=project.completion_criteria,
            verification_note=project.verification_note,
            verified_at=project.verified_at,
            summary=self._summary(task_list),
            milestones=[
                ProjectMilestoneResponse(
                    id=item.id,
                    title=item.title,
                    sequence=item.sequence,
                    status=item.status,
                    completion_criteria=item.completion_criteria,
                    completed_at=item.completed_at,
                    created_at=item.created_at,
                )
                for item in (milestones or [])
            ]
            if include_children
            else [],
            tasks=[self._task_response(task) for task in task_list] if include_children else [],
            events=[
                ProjectEventResponse(
                    id=item.id,
                    kind=item.kind,
                    actor=item.actor,
                    task_id=item.task_id,
                    detail=item.detail,
                    created_at=item.created_at,
                )
                for item in (events or [])
            ]
            if include_children
            else [],
            created_at=project.created_at,
            updated_at=project.updated_at,
            finished_at=project.finished_at,
        )

    async def _owned(self, conn, user_id: UUID, project_id: UUID) -> ProjectRecord:
        project = await projects.get(conn, user_id, project_id)
        if project is None:
            raise not_found("Project")
        return project

    # -- user actions -------------------------------------------------------

    async def create(self, user_id: UUID, payload: ProjectCreate) -> ProjectResponse:
        async with self._db.transaction() as conn:
            project = await projects.create(conn, user_id, payload)
            await projects.add_event(
                conn,
                user_id,
                project.id,
                kind="created",
                actor="user",
                detail=payload.goal[:500],
            )
        return self._response(project)

    async def list(
        self, user_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[ProjectResponse], bool]:
        async with self._db.connection() as conn:
            records, has_more = await projects.list_page(conn, user_id, limit=limit, offset=offset)
            responses = []
            for record in records:
                tasks = await projects.tasks(conn, user_id, record.id)
                responses.append(self._response(record, tasks=tasks, include_children=False))
        return responses, has_more

    async def get(self, user_id: UUID, project_id: UUID) -> ProjectResponse:
        async with self._db.connection() as conn:
            project = await self._owned(conn, user_id, project_id)
            milestones = await projects.milestones(conn, user_id, project_id)
            tasks = await projects.tasks(conn, user_id, project_id)
            events = await projects.events(conn, user_id, project_id)
        return self._response(project, milestones=milestones, tasks=tasks, events=events)

    async def update(
        self, user_id: UUID, project_id: UUID, payload: ProjectUpdate
    ) -> ProjectResponse:
        async with self._db.transaction() as conn:
            updated = await projects.update(conn, user_id, project_id, payload)
            if updated is None:
                if await projects.get(conn, user_id, project_id) is None:
                    raise not_found("Project")
                raise ApiError(409, ErrorCode.CONFLICT, "Project cannot be edited now")
            await projects.add_event(conn, user_id, project_id, kind="updated", actor="user")
        return await self.get(user_id, project_id)

    async def set_status(self, user_id: UUID, project_id: UUID, status: str) -> ProjectResponse:
        agent_run_ids: list[UUID] = []
        async with self._db.transaction() as conn:
            project = await self._owned(conn, user_id, project_id)
            allowed = {
                "paused": {"active"},
                "active": {"paused"},
                "cancelled": {"active", "paused"},
            }
            if project.status not in allowed.get(status, set()):
                raise ApiError(409, ErrorCode.CONFLICT, f"Project cannot move to {status} now")
            updated = await projects.set_status(conn, user_id, project_id, status)
            if status == "cancelled":
                for task in await projects.tasks(conn, user_id, project_id):
                    if task.status not in _TERMINAL:
                        await projects.set_task_status(conn, user_id, task.id, "cancelled")
                        if task.status == "running" and task.agent_run_id:
                            agent_run_ids.append(task.agent_run_id)
            await projects.add_event(
                conn,
                user_id,
                project_id,
                kind={"paused": "paused", "active": "resumed", "cancelled": "cancelled"}[status],
                actor="user",
            )
        for run_id in agent_run_ids:
            if self._orchestrator is not None:
                try:
                    await self._orchestrator.cancel(user_id, run_id)
                except Exception:
                    logger.warning("project cancellation could not stop an agent run")
        return self._response(updated)

    async def verify(self, user_id: UUID, project_id: UUID, note: str) -> ProjectResponse:
        async with self._db.transaction() as conn:
            project = await self._owned(conn, user_id, project_id)
            if project.status not in ("active", "paused"):
                raise ApiError(409, ErrorCode.CONFLICT, "Project is not open")
            if not project.completion_criteria.strip():
                raise ApiError(
                    422,
                    ErrorCode.VALIDATION_ERROR,
                    "Add completion criteria before verifying the project.",
                )
            tasks = await projects.tasks(conn, user_id, project_id)
            if not tasks:
                raise ApiError(
                    422, ErrorCode.VALIDATION_ERROR, "A project needs at least one task."
                )
            incomplete = [task for task in tasks if task.status not in _TERMINAL]
            if incomplete:
                raise ApiError(
                    409,
                    ErrorCode.CONFLICT,
                    f"{len(incomplete)} task(s) are not complete yet.",
                )
            verified = await projects.verify(conn, user_id, project_id, note)
            if verified is None:
                raise ApiError(409, ErrorCode.CONFLICT, "Project is not open")
            await projects.add_event(
                conn, user_id, project_id, kind="verified", actor="user", detail=note
            )
        return await self.get(user_id, project_id)

    async def add_milestone(
        self, user_id: UUID, project_id: UUID, payload: ProjectMilestoneCreate
    ) -> ProjectResponse:
        async with self._db.transaction() as conn:
            project = await self._owned(conn, user_id, project_id)
            if project.status not in ("active", "paused"):
                raise ApiError(409, ErrorCode.CONFLICT, "Project is not open")
            milestone = await projects.add_milestone(conn, user_id, project_id, payload)
            if milestone is None:
                raise not_found("Project")
            await projects.add_event(
                conn,
                user_id,
                project_id,
                kind="milestone_added",
                actor="user",
                detail=payload.title,
            )
        return await self.get(user_id, project_id)

    async def add_task(
        self, user_id: UUID, project_id: UUID, payload: ProjectTaskCreate
    ) -> ProjectResponse:
        async with self._db.transaction() as conn:
            project = await self._owned(conn, user_id, project_id)
            if project.status not in ("active", "paused"):
                raise ApiError(409, ErrorCode.CONFLICT, "Project is not open")
            existing = {task.id for task in await projects.tasks(conn, user_id, project_id)}
            unknown = [str(dep) for dep in payload.depends_on if dep not in existing]
            if unknown:
                raise ApiError(
                    422,
                    ErrorCode.VALIDATION_ERROR,
                    "Dependencies must be tasks of this project.",
                )
            if payload.milestone_id is not None:
                milestone_ids = {
                    item.id for item in await projects.milestones(conn, user_id, project_id)
                }
                if payload.milestone_id not in milestone_ids:
                    raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Unknown milestone.")
            task = await projects.add_task(conn, user_id, project_id, payload)
            if task is None:
                raise not_found("Project")
            await projects.add_event(
                conn,
                user_id,
                project_id,
                kind="task_added",
                actor="user",
                task_id=task.id,
                detail=payload.title,
            )
        return await self.get(user_id, project_id)

    async def _task_action(
        self,
        user_id: UUID,
        project_id: UUID,
        task_id: UUID,
        action,
        *,
        event_kind: str,
        detail: str = "",
    ) -> ProjectResponse:
        async with self._db.transaction() as conn:
            await self._owned(conn, user_id, project_id)
            task = await projects.get_task(conn, user_id, task_id)
            if task is None or task.project_id != project_id:
                raise not_found("Task")
            updated = await action(conn, task)
            if updated is None:
                raise ApiError(409, ErrorCode.CONFLICT, "Task cannot change state now")
            await projects.add_event(
                conn,
                user_id,
                project_id,
                kind=event_kind,
                actor="user",
                task_id=task.id,
                detail=detail or task.title,
            )
        return await self.get(user_id, project_id)

    async def approve_task(self, user_id: UUID, project_id: UUID, task_id: UUID) -> ProjectResponse:
        return await self._task_action(
            user_id,
            project_id,
            task_id,
            lambda conn, task: projects.approve_task(conn, user_id, task_id),
            event_kind="task_approved",
        )

    async def complete_task(
        self, user_id: UUID, project_id: UUID, task_id: UUID, note: str
    ) -> ProjectResponse:
        async def action(conn, task):
            if task.status in _TERMINAL:
                return None
            return await projects.set_task_status(
                conn, user_id, task_id, "completed", completion_note=note or "Completed by user."
            )

        return await self._task_action(
            user_id,
            project_id,
            task_id,
            action,
            event_kind="task_completed",
            detail=note,
        )

    async def retry_task(self, user_id: UUID, project_id: UUID, task_id: UUID) -> ProjectResponse:
        async def action(conn, task):
            if task.status not in ("failed", "blocked", "waiting_input"):
                return None
            return await projects.set_task_status(conn, user_id, task_id, "ready", last_error=None)

        return await self._task_action(
            user_id,
            project_id,
            task_id,
            action,
            event_kind="task_retried",
        )

    async def add_note(self, user_id: UUID, project_id: UUID, detail: str) -> ProjectResponse:
        async with self._db.transaction() as conn:
            await self._owned(conn, user_id, project_id)
            await projects.add_event(
                conn, user_id, project_id, kind="note", actor="user", detail=detail
            )
        return await self.get(user_id, project_id)

    # -- bounded autonomous tick -------------------------------------------

    async def tick(self, *, limit: int | None = None) -> ProjectTickResponse:
        batch = limit or self._settings.project_batch_size
        claimed = transitions = 0
        seen: list[UUID] = []
        for _ in range(batch):
            async with self._db.transaction() as conn:
                await projects.recover_expired(conn)
                project = await projects.claim(
                    conn,
                    lease_seconds=self._settings.project_lease_seconds,
                    exclude=seen,
                )
            if project is None:
                break
            seen.append(project.id)
            claimed += 1
            checkpoint = dict(project.checkpoint)
            try:
                changed, checkpoint = await self._advance(project)
                transitions += changed
            except Exception:
                logger.exception("project tick failed")
            finally:
                async with self._db.transaction() as conn:
                    await projects.release(
                        conn,
                        project.user_id,
                        project.id,
                        project.lease_token,
                        checkpoint=checkpoint,
                    )
        return ProjectTickResponse(claimed=claimed, transitions=transitions)

    async def _advance(self, project: ProjectRecord) -> tuple[int, dict]:
        checkpoint = dict(project.checkpoint)
        transitions = 0
        async with self._db.connection() as conn:
            tasks = await projects.tasks(conn, project.user_id, project.id)
        by_id = {task.id: task for task in tasks}

        # 1. Synchronize tasks backed by agent runs.
        for task in tasks:
            if task.status != "running" or task.agent_run_id is None:
                continue
            async with self._db.connection() as conn:
                run = await agent_runs.get(conn, project.user_id, task.agent_run_id)
            if run is None:
                continue
            if run.status == "completed":
                summary = str((run.result or {}).get("summary", ""))[:500] or "Agent finished."
                async with self._db.transaction() as conn:
                    await projects.set_task_status(
                        conn, project.user_id, task.id, "completed", completion_note=summary
                    )
                    await projects.add_event(
                        conn,
                        project.user_id,
                        project.id,
                        kind="task_completed",
                        actor="agent",
                        task_id=task.id,
                        detail=summary,
                    )
                transitions += 1
            elif run.status in ("failed", "cancelled"):
                error = (run.error or f"Agent run {run.status}")[:500]
                retry = run.status == "failed" and task.attempt_count < task.max_attempts
                async with self._db.transaction() as conn:
                    await projects.set_task_status(
                        conn,
                        project.user_id,
                        task.id,
                        "ready" if retry else "failed",
                        last_error=error,
                    )
                    await projects.add_event(
                        conn,
                        project.user_id,
                        project.id,
                        kind="task_failed",
                        actor="agent",
                        task_id=task.id,
                        detail=("Will retry: " if retry else "") + error,
                    )
                transitions += 1
            elif run.status == "waiting_user":
                async with self._db.transaction() as conn:
                    await projects.set_task_status(conn, project.user_id, task.id, "waiting_input")
                    await projects.add_event(
                        conn,
                        project.user_id,
                        project.id,
                        kind="task_blocked",
                        actor="agent",
                        task_id=task.id,
                        detail="The agent needs input.",
                    )
                transitions += 1

        # Re-read: step 1 changed rows.
        async with self._db.connection() as conn:
            tasks = await projects.tasks(conn, project.user_id, project.id)
        by_id = {task.id: task for task in tasks}

        # 2. Dependency promotion / blocking and approval gates.
        for task in tasks:
            if task.status not in ("pending", "ready"):
                continue
            dependencies = [by_id.get(dep) for dep in task.depends_on]
            if any(dep is None for dep in dependencies):
                async with self._db.transaction() as conn:
                    await projects.set_task_status(conn, project.user_id, task.id, "blocked")
                    await projects.add_event(
                        conn,
                        project.user_id,
                        project.id,
                        kind="task_blocked",
                        actor="system",
                        task_id=task.id,
                        detail="A dependency no longer exists.",
                    )
                transitions += 1
                continue
            if any(dep.status in _BLOCKING for dep in dependencies):
                async with self._db.transaction() as conn:
                    await projects.set_task_status(conn, project.user_id, task.id, "blocked")
                    await projects.add_event(
                        conn,
                        project.user_id,
                        project.id,
                        kind="task_blocked",
                        actor="system",
                        task_id=task.id,
                        detail="A dependency failed or was cancelled.",
                    )
                transitions += 1
                continue
            if not all(dep.status == "completed" for dep in dependencies):
                continue
            if task.status == "pending":
                async with self._db.transaction() as conn:
                    await projects.set_task_status(conn, project.user_id, task.id, "ready")
                transitions += 1
            if task.requires_approval and task.approved_at is None:
                async with self._db.transaction() as conn:
                    await projects.set_task_status(
                        conn, project.user_id, task.id, "waiting_approval"
                    )
                    await projects.add_event(
                        conn,
                        project.user_id,
                        project.id,
                        kind="task_blocked",
                        actor="system",
                        task_id=task.id,
                        detail="Waiting for your approval.",
                    )
                transitions += 1

        # 3. Start at most one eligible agent task.
        async with self._db.connection() as conn:
            tasks = await projects.tasks(conn, project.user_id, project.id)
        candidates = sorted(
            (task for task in tasks if task.status == "ready" and task.kind == "agent"),
            key=lambda task: task.created_at,
        )
        if candidates and self._orchestrator is not None:
            task = candidates[0]
            try:
                run = await self._orchestrator.create_run(
                    project.user_id,
                    (
                        f"Project: {project.title}\nGoal: {project.goal}\n"
                        f"Task: {task.title}\n{task.description}"
                    )[:4000],
                )
                async with self._db.transaction() as conn:
                    await projects.set_task_status(
                        conn,
                        project.user_id,
                        task.id,
                        "running",
                        agent_run_id=run.id,
                        increment_attempt=True,
                    )
                    await projects.add_event(
                        conn,
                        project.user_id,
                        project.id,
                        kind="task_started",
                        actor="system",
                        task_id=task.id,
                        detail=task.title,
                    )
                transitions += 1
            except Exception:
                logger.warning("project task could not start")
                async with self._db.transaction() as conn:
                    await projects.set_task_status(
                        conn,
                        project.user_id,
                        task.id,
                        "failed",
                        last_error="Could not start the agent run",
                    )
                transitions += 1

        # 4. One-time notice when everything is finished (never auto-complete).
        if (
            tasks
            and all(task.status in _TERMINAL for task in tasks)
            and not checkpoint.get("verification_notice")
        ):
            async with self._db.transaction() as conn:
                await projects.add_event(
                    conn,
                    project.user_id,
                    project.id,
                    kind="tick",
                    actor="system",
                    detail=(
                        "All tasks are finished. Review the completion criteria "
                        "and verify the project."
                    ),
                )
            checkpoint["verification_notice"] = True

        checkpoint["last_action_at"] = datetime.now(UTC).isoformat()
        return transitions, checkpoint
