"""M14 long-running projects: durable graph, dependencies, verification, ticks."""

from types import SimpleNamespace

import pytest

from app.contracts import (
    ProjectCreate,
    ProjectMilestoneCreate,
    ProjectTaskCreate,
)
from app.errors import ApiError
from app.projects.service import ProjectService
from app.repositories import agent_runs, projects


class FakeOrchestrator:
    """Creates real durable agent runs so the project tick can synchronize them."""

    def __init__(self, db) -> None:
        self._db = db
        self.created: list = []
        self.cancelled: list = []

    async def create_run(self, user_id, request):
        async with self._db.transaction() as conn:
            record = await agent_runs.create(
                conn, user_id, request=request[:4000], graph=["planning"], max_calls=1
            )
        self.created.append(record.id)
        return SimpleNamespace(id=record.id, status="queued", result=None, error=None)

    async def cancel(self, user_id, run_id):
        self.cancelled.append(run_id)


def service(db, settings, orchestrator=None):
    return ProjectService(db=db, settings=settings, orchestrator=orchestrator)


async def make_project(project_service, user_id, criteria="All work verified"):
    return await project_service.create(
        user_id,
        ProjectCreate(
            title="Launch",
            goal="Ship the launch plan",
            constraints=["no paid services"],
            completion_criteria=criteria,
        ),
    )


async def add_task(project_service, user_id, project_id, title, **kwargs):
    response = await project_service.add_task(
        user_id, project_id, ProjectTaskCreate(title=title, **kwargs)
    )
    return next(task for task in response.tasks if task.title == title)


async def test_create_list_get_and_owner_isolation(client, users, auth_headers, fake_jwks):
    alice = auth_headers(users["alice"])
    bob = auth_headers(users["bob"])
    created = await client.post(
        "/v1/projects",
        headers=alice,
        json={"title": "Launch", "goal": "Ship it", "completion_criteria": "Done"},
    )
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["status"] == "active"
    assert project["summary"]["total_tasks"] == 0
    assert [
        item["id"] for item in (await client.get("/v1/projects", headers=alice)).json()["items"]
    ] == [project["id"]]
    assert (await client.get(f"/v1/projects/{project['id']}", headers=bob)).status_code == 404
    assert (
        await client.post(f"/v1/projects/{project['id']}/pause", headers=bob)
    ).status_code == 404
    assert (
        await client.post(
            f"/v1/projects/{project['id']}/tasks",
            headers=bob,
            json={"title": "hijack"},
        )
    ).status_code == 404
    assert (await client.get("/v1/projects", headers=bob)).json()["items"] == []


async def test_milestone_task_and_dependency_validation(db, users, api_settings):
    project_service = service(db, api_settings)
    project = await make_project(project_service, users["alice"])
    with_milestone = await project_service.add_milestone(
        users["alice"], project.id, ProjectMilestoneCreate(title="Design")
    )
    milestone = with_milestone.milestones[0]
    first = await add_task(
        project_service, users["alice"], project.id, "Write spec", milestone_id=milestone.id
    )
    await add_task(project_service, users["alice"], project.id, "Review", depends_on=[first.id])

    # A dependency from another project (or a non-task id) is rejected.
    other = await make_project(project_service, users["bob"])
    with pytest.raises(ApiError):
        await project_service.add_task(
            users["alice"],
            project.id,
            ProjectTaskCreate(title="Foreign dep", depends_on=[other.id]),
        )


async def test_tick_promotes_dependencies_and_blocks_on_failure(db, users, api_settings):
    project_service = service(db, api_settings)
    project = await make_project(project_service, users["alice"])
    first = await add_task(project_service, users["alice"], project.id, "First")
    second = await add_task(
        project_service, users["alice"], project.id, "Second", depends_on=[first.id]
    )

    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    statuses = {task.id: task.status for task in detail.tasks}
    assert statuses[first.id] == "ready"
    assert statuses[second.id] == "pending"

    async with db.transaction() as conn:
        await projects.set_task_status(conn, users["alice"], first.id, "failed")
    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    statuses = {task.id: task.status for task in detail.tasks}
    assert statuses[second.id] == "blocked"


async def test_approval_gate(db, users, api_settings):
    project_service = service(db, api_settings)
    project = await make_project(project_service, users["alice"])
    task = await add_task(
        project_service, users["alice"], project.id, "Risky", requires_approval=True
    )
    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    assert next(t for t in detail.tasks if t.id == task.id).status == "waiting_approval"

    approved = await project_service.approve_task(users["alice"], project.id, task.id)
    assert next(t for t in approved.tasks if t.id == task.id).status == "ready"
    assert next(t for t in approved.tasks if t.id == task.id).approved_at is not None


async def test_verification_is_explicit_and_truthful(db, users, api_settings):
    project_service = service(db, api_settings)
    project = await make_project(project_service, users["alice"], criteria="")
    task = await add_task(project_service, users["alice"], project.id, "Do it")

    with pytest.raises(ApiError) as no_criteria:
        await project_service.verify(users["alice"], project.id, "Looks fine")
    assert no_criteria.value.status_code == 422

    async with db.transaction() as conn:
        await conn.execute(
            "update public.projects set completion_criteria = 'Tests pass' where id = $1",
            project.id,
        )
    with pytest.raises(ApiError) as incomplete:
        await project_service.verify(users["alice"], project.id, "Looks fine")
    assert incomplete.value.status_code == 409

    await project_service.complete_task(users["alice"], project.id, task.id, "Tests pass")
    verified = await project_service.verify(users["alice"], project.id, "Ran the suite")
    assert verified.status == "completed"
    assert verified.verified_at is not None
    assert verified.verification_note == "Ran the suite"


async def test_all_tasks_completed_does_not_auto_complete(db, users, api_settings):
    project_service = service(db, api_settings)
    project = await make_project(project_service, users["alice"])
    task = await add_task(project_service, users["alice"], project.id, "Only task")
    await project_service.complete_task(users["alice"], project.id, task.id, "done")
    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    assert detail.status == "active"  # verification is a user act
    assert any("verify" in event.detail.lower() for event in detail.events)


async def test_agent_task_starts_and_synchronizes(db, users, api_settings):
    orchestrator = FakeOrchestrator(db)
    project_service = service(db, api_settings, orchestrator)
    project = await make_project(project_service, users["alice"])
    task = await add_task(project_service, users["alice"], project.id, "Research", kind="agent")

    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    running = next(t for t in detail.tasks if t.id == task.id)
    assert running.status == "running"
    assert running.agent_run_id is not None
    assert running.attempt_count == 1
    assert orchestrator.created == [running.agent_run_id]

    async with db.transaction() as conn:
        await conn.execute(
            "update public.agent_runs set status = 'completed', "
            'result = \'{"summary": "research done"}\'::jsonb where id = $1',
            running.agent_run_id,
        )
    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    finished = next(t for t in detail.tasks if t.id == task.id)
    assert finished.status == "completed"
    assert finished.completion_note == "research done"


async def test_agent_failure_retries_then_fails(db, users, api_settings):
    orchestrator = FakeOrchestrator(db)
    project_service = service(db, api_settings, orchestrator)
    project = await make_project(project_service, users["alice"])
    task = await add_task(
        project_service, users["alice"], project.id, "Research", kind="agent", max_attempts=1
    )
    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    run_id = next(t for t in detail.tasks if t.id == task.id).agent_run_id
    async with db.transaction() as conn:
        await conn.execute(
            "update public.agent_runs set status = 'failed', error = 'provider down' where id = $1",
            run_id,
        )
    await project_service.tick()
    detail = await project_service.get(users["alice"], project.id)
    failed = next(t for t in detail.tasks if t.id == task.id)
    assert failed.status == "failed"
    assert failed.last_error == "provider down"

    retried = await project_service.retry_task(users["alice"], project.id, task.id)
    assert next(t for t in retried.tasks if t.id == task.id).status == "ready"


async def test_pause_resume_cancel(db, users, api_settings):
    project_service = service(db, api_settings)
    project = await make_project(project_service, users["alice"])
    paused = await project_service.set_status(users["alice"], project.id, "paused")
    assert paused.status == "paused"
    assert (await project_service.tick()).claimed == 0  # only active projects are ticked

    resumed = await project_service.set_status(users["alice"], project.id, "active")
    assert resumed.status == "active"
    cancelled = await project_service.set_status(users["alice"], project.id, "cancelled")
    assert cancelled.status == "cancelled"
    assert cancelled.finished_at is not None


async def test_concurrent_project_claims(db, users, api_settings):
    project_service = service(db, api_settings)
    await make_project(project_service, users["alice"])

    async def claim():
        async with db.transaction() as conn:
            return await projects.claim(conn, lease_seconds=60)

    import asyncio

    results = await asyncio.gather(claim(), claim())
    assert len([result for result in results if result is not None]) == 1


async def test_tick_is_bounded(db, users, api_settings):
    project_service = service(db, api_settings)
    await make_project(project_service, users["alice"])
    await make_project(project_service, users["alice"])
    first = await project_service.tick(limit=1)
    second = await project_service.tick(limit=1)
    assert first.claimed == 1
    assert second.claimed == 1


async def test_project_notes_are_durable_memory(db, users, api_settings):
    project_service = service(db, api_settings)
    project = await make_project(project_service, users["alice"])
    detail = await project_service.add_note(
        users["alice"], project.id, "Decision: keep the Graphite theme."
    )
    assert any(event.kind == "note" and "Graphite" in event.detail for event in detail.events)
