"""Scheduling tests against real PostgreSQL."""

import asyncio
from datetime import UTC, datetime, timedelta

from app.config import Settings
from app.contracts import AutomationCreate, AutomationUpdate
from app.repositories import automations
from app.scheduling.recurrence import Schedule, next_occurrence_after
from app.scheduling.service import SchedulerService, compute_occurrences
from app.services.notifications import NotificationService
from tests.workflow_helpers import grant, seed_workflow, step_spec


def make_scheduler(db: Settings, settings: Settings) -> SchedulerService:
    return SchedulerService(db=db, settings=settings, notifier=NotificationService(db))


async def create_ready_workflow(db, user_id, *, title="Scheduled workflow"):
    await grant(db, user_id, "system.get_current_time")
    workflow, _ = await seed_workflow(db, user_id, [step_spec(1)], title=title)
    return workflow


async def automations_for(db, user_id):
    async with db.connection() as conn:
        return await conn.fetch("select * from public.automations where user_id = $1", user_id)


async def test_one_time_automation_creates_one_execution(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    when = datetime.now(UTC) - timedelta(seconds=10)
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="One shot",
            workflow_id=workflow.id,
            schedule={
                "freq": "once",
                "scheduled_at": when.isoformat(),
            },
            timezone="UTC",
        ),
    )
    assert created.kind == "one_time"

    async with db.connection() as conn:
        await conn.execute(
            "update public.automations set next_run_at = now() - interval '1 second' where id = $1",
            created.id,
        )
    result = await service.dispatch(worker_id="dispatcher")

    assert result.claimed == 1
    assert result.dispatched == 1
    async with db.connection() as conn:
        occurrences = await conn.fetch(
            "select * from public.scheduled_occurrences where automation_id = $1",
            created.id,
        )
        executions = await conn.fetchval("select count(*) from public.workflow_executions")
        status = await conn.fetchval(
            "select status from public.automations where id = $1", created.id
        )
    assert len(occurrences) == 1
    assert executions == 1
    assert status == "completed"


async def test_duplicate_dispatch_is_idempotent(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="Recurring",
            workflow_id=workflow.id,
            schedule={"freq": "daily", "hour": 12, "minute": 0},
            timezone="UTC",
            misfire_policy="catch_up",
        ),
    )
    automation_id = created.id
    async with db.connection() as conn:
        await conn.execute(
            "update public.automations set next_run_at = now() - interval '1 second' where id = $1",
            automation_id,
        )

    first = await service.dispatch(worker_id="a")
    second = await service.dispatch(worker_id="b")

    assert first.dispatched == 1
    assert second.dispatched == 0
    async with db.connection() as conn:
        assert (
            await conn.fetchval(
                "select count(*) from public.scheduled_occurrences where automation_id = $1",
                automation_id,
            )
            == 1
        )
        assert await conn.fetchval("select count(*) from public.workflow_executions") == 1


async def test_concurrent_dispatch_claims_once(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="Concurrent",
            workflow_id=workflow.id,
            schedule={"freq": "daily", "hour": 12, "minute": 0},
            timezone="UTC",
            misfire_policy="catch_up",
        ),
    )
    async with db.connection() as conn:
        await conn.execute(
            "update public.automations set next_run_at = now() - interval '1 second' where id = $1",
            created.id,
        )

    results = await asyncio.gather(service.dispatch(worker_id="a"), service.dispatch(worker_id="b"))

    assert sum(result.claimed for result in results) == 1
    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.workflow_executions") == 1


async def test_pause_resume_update_cancel(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="Manage",
            workflow_id=workflow.id,
            schedule={"freq": "daily", "hour": 12, "minute": 0},
            timezone="UTC",
        ),
    )
    automation_id = created.id

    await service.pause(users["alice"], automation_id)
    assert (await service.get(users["alice"], automation_id)).status == "paused"
    async with db.connection() as conn:
        await conn.execute(
            "update public.automations set next_run_at = now() - interval '1 second' where id = $1",
            automation_id,
        )
    assert (await service.dispatch(worker_id="a")).claimed == 0

    await service.resume(users["alice"], automation_id)
    assert (await service.get(users["alice"], automation_id)).status == "active"

    updated = await service.update(
        users["alice"],
        automation_id,
        AutomationUpdate(
            schedule={"freq": "weekly", "byweekday": [0], "hour": 9, "minute": 0},
            timezone="Europe/Berlin",
            misfire_policy="coalesce",
            max_catch_up=2,
        ),
    )
    assert updated.timezone == "Europe/Berlin"
    assert updated.misfire_policy == "coalesce"

    await service.cancel(users["alice"], automation_id)
    assert (await service.get(users["alice"], automation_id)).status == "cancelled"


async def test_misfire_policies_are_bounded(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    for policy in ("skip", "coalesce", "catch_up"):
        created = await service.create(
            users["alice"],
            AutomationCreate(
                title=f"Misfire {policy}",
                workflow_id=workflow.id,
                schedule={"freq": "daily", "hour": 12, "minute": 0},
                timezone="UTC",
                misfire_policy=policy,
                max_catch_up=3,
            ),
        )
        async with db.connection() as conn:
            await conn.execute(
                "update public.automations set next_run_at = $2 where id = $1",
                created.id,
                datetime.now(UTC) - timedelta(days=10),
            )
            stored = await conn.fetchrow(
                "select * from public.automations where id = $1", created.id
            )
        plan = compute_occurrences(
            automations.AutomationRecord(**dict(stored)), now=datetime.now(UTC)
        )
        if policy == "skip":
            assert plan.occurrences == []
            assert plan.skipped > 0
        elif policy == "coalesce":
            assert len(plan.occurrences) == 1
        else:
            assert len(plan.occurrences) == 3
            assert plan.skipped > 0


async def test_dst_gap_and_overlap_presolve():
    schedule = Schedule.model_validate({"freq": "daily", "hour": 2, "minute": 30})
    after = datetime(2026, 3, 7, 12, 0, tzinfo=UTC)
    result = next_occurrence_after(after, schedule, "America/New_York")
    assert result == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)

    schedule = Schedule.model_validate({"freq": "daily", "hour": 1, "minute": 30})
    after = datetime(2026, 10, 31, 12, 0, tzinfo=UTC)
    result = next_occurrence_after(after, schedule, "America/New_York")
    assert result == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)


async def test_timezone_change_recomputes_next_run(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="TZ",
            workflow_id=workflow.id,
            schedule={"freq": "daily", "hour": 9, "minute": 0},
            timezone="UTC",
        ),
    )
    old_next = created.next_run_at
    updated = await service.update(
        users["alice"],
        created.id,
        AutomationUpdate(
            schedule={"freq": "daily", "hour": 9, "minute": 0},
            timezone="Asia/Tokyo",
            misfire_policy="skip",
            max_catch_up=1,
        ),
    )
    assert updated.timezone == "Asia/Tokyo"
    assert updated.next_run_at != old_next


async def test_stuck_automation_is_recovered(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="Stuck",
            workflow_id=workflow.id,
            schedule={"freq": "daily", "hour": 12, "minute": 0},
            timezone="UTC",
            misfire_policy="catch_up",
        ),
    )
    async with db.connection() as conn:
        await conn.execute(
            "alter table public.automations disable trigger automations_set_updated_at"
        )
        await conn.execute(
            """
            update public.automations
               set status = 'running',
                   updated_at = now() - interval '1 hour',
                   next_run_at = now() - interval '1 second'
             where id = $1
            """,
            created.id,
        )
        await conn.execute(
            "alter table public.automations enable trigger automations_set_updated_at"
        )
    result = await service.dispatch(worker_id="recover")
    assert result.claimed == 1
    assert result.dispatched == 1


async def test_cross_user_automation_isolation(db, users, api_settings):
    workflow = await create_ready_workflow(db, users["alice"])
    service = make_scheduler(db, api_settings)
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="Private",
            workflow_id=workflow.id,
            schedule={"freq": "daily", "hour": 12},
            timezone="UTC",
        ),
    )
    assert (await service.get(users["alice"], created.id)).title == "Private"
    try:
        await service.get(users["bob"], created.id)
        raise AssertionError("cross-user access should fail")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
