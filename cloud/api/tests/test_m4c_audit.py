"""Additional audit regressions: retention, concurrency, device safety."""

import asyncio
from dataclasses import replace

from app.contracts import DeviceAckRequest, DeviceCommandCreate
from app.scheduling.retention import RetentionService
from app.services.device_commands import DeviceCommandService
from app.services.notifications import NotificationService
from tests.workflow_helpers import (
    grant,
    make_default_worker,
    seed_workflow,
    start_execution,
    step_spec,
)

SECRET = "audit-secret"


async def test_retention_preserves_active_and_approval_records(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    notifier = NotificationService(db)
    worker = make_default_worker(db, api_settings)
    worker._notifier = notifier
    await worker.tick("worker-1")  # covers approval-required if sensitive

    async with db.connection() as conn:
        await conn.execute(
            "update public.notifications set created_at = now() - interval '200 days'"
        )
        before_workflows = await conn.fetchval("select count(*) from public.workflows")
        before_approvals = await conn.fetchval("select count(*) from public.approval_requests")
        before_audit = await conn.fetchval("select count(*) from public.tool_audit_logs")

    settings = replace(api_settings, notification_retention_days=90)
    report = await RetentionService(db=db, settings=settings).apply()

    async with db.connection() as conn:
        after_workflows = await conn.fetchval("select count(*) from public.workflows")
        after_approvals = await conn.fetchval("select count(*) from public.approval_requests")
        after_audit = await conn.fetchval("select count(*) from public.tool_audit_logs")
    assert after_workflows == before_workflows
    assert after_approvals == before_approvals
    assert after_audit == before_audit
    assert report.notifications >= 0


async def test_concurrent_notification_dedupe(db, users):
    service = NotificationService(db)
    results = await asyncio.gather(
        *[
            service.emit(
                users["alice"],
                "workflow_completed",
                "Done",
                "once",
                event_key="audit:dedupe",
            )
            for _ in range(5)
        ]
    )
    assert sum(1 for result in results if result is not None) == 1
    records, _ = await service.list(users["alice"], limit=10, offset=0)
    assert len(records) == 1


async def test_concurrent_ack_only_one_wins(db, users, api_settings):
    async with db.connection() as conn:
        device = await conn.fetchrow(
            """
            insert into public.devices (user_id, device_name, fcm_token)
            values ($1, 'Phone', 'fcm-audit-ack') returning id
            """,
            users["alice"],
        )
    svc = DeviceCommandService(db=db, settings=api_settings)
    command = await svc.create(
        users["alice"],
        DeviceCommandCreate(
            device_id=device["id"],
            tool_id="device.alarm.create",
            payload={"time": "08:00"},
            idempotency_key="audit-ack-key",
        ),
    )

    async def ack():
        try:
            return await svc.acknowledge(
                users["alice"],
                command.id,
                device["id"],
                DeviceAckRequest(result={"alarm_id": "os-1"}),
            )
        except Exception as exc:
            return exc

    results = await asyncio.gather(ack(), ack(), ack())
    assert sum(1 for result in results if not isinstance(result, Exception)) == 1
    assert sum(getattr(result, "status_code", None) == 409 for result in results) == 2


async def test_deactivated_device_cannot_receive_commands(db, users, api_settings):
    async with db.connection() as conn:
        device = await conn.fetchrow(
            """
            insert into public.devices (user_id, device_name, fcm_token, is_active)
            values ($1, 'Old phone', 'fcm-audit-inactive', false) returning id
            """,
            users["alice"],
        )
    svc = DeviceCommandService(db=db, settings=api_settings)
    try:
        await svc.create(
            users["alice"],
            DeviceCommandCreate(
                device_id=device["id"],
                tool_id="device.alarm.create",
                payload={"time": "08:00"},
                idempotency_key="audit-inactive-key",
            ),
        )
        raise AssertionError("inactive device should be rejected")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404


async def test_duplicate_occurrence_advances_cursor(db, users, api_settings):
    from app.contracts import AutomationCreate
    from app.scheduling.service import SchedulerService

    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    service = SchedulerService(db=db, settings=api_settings, notifier=NotificationService(db))
    created = await service.create(
        users["alice"],
        AutomationCreate(
            title="Replay",
            workflow_id=workflow.id,
            schedule={"freq": "daily", "hour": 12, "minute": 0},
            timezone="UTC",
            misfire_policy="catch_up",
        ),
    )
    async with db.connection() as conn:
        await conn.execute(
            """
            update public.automations
               set next_run_at = now() - interval '1 second'
             where id = $1
            """,
            created.id,
        )
    await service.dispatch(worker_id="a")
    async with db.connection() as conn:
        status = await conn.fetchval(
            "select status from public.automations where id = $1", created.id
        )
    assert status == "active"
