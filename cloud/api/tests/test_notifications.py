"""Persistent in-app notifications (real PostgreSQL)."""

from app.services.notifications import NotificationService


async def test_emit_and_pagination(db, users):
    service = NotificationService(db)
    for index in range(3):
        await service.emit(users["alice"], "workflow_completed", "Done", f"Run {index}")
    records, has_more = await service.list(users["alice"], limit=2, offset=0)
    assert len(records) == 2 and has_more is True
    second, has_more2 = await service.list(users["alice"], limit=2, offset=2)
    assert len(second) == 1 and has_more2 is False


async def test_user_isolation(db, users):
    service = NotificationService(db)
    created_id = await service.emit(users["alice"], "workflow_failed", "Failed", "A")
    assert created_id is not None

    alice, _ = await service.list(users["alice"], limit=10, offset=0)
    bob, _ = await service.list(users["bob"], limit=10, offset=0)
    assert len(alice) == 1 and bob == []

    try:
        await service.get(users["bob"], created_id)
        raise AssertionError("cross-user read should fail")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404


async def test_read_transitions_and_mark_all(db, users):
    service = NotificationService(db)
    first = await service.emit(users["alice"], "workflow_completed", "One", "a")
    await service.emit(users["alice"], "workflow_failed", "Two", "b")

    updated = await service.mark_read(users["alice"], first)
    assert updated.read_at is not None
    unread, _ = await service.list(users["alice"], limit=10, offset=0, unread_only=True)
    assert len(unread) == 1

    count = await service.mark_all_read(users["alice"])
    assert count == 1
    unread, _ = await service.list(users["alice"], limit=10, offset=0, unread_only=True)
    assert unread == []


async def test_duplicate_event_key_creates_one_notification(db, users):
    service = NotificationService(db)
    first = await service.emit(
        users["alice"],
        "workflow_completed",
        "Done",
        "once",
        event_key="workflow_completed:run-1",
    )
    second = await service.emit(
        users["alice"],
        "workflow_completed",
        "Done",
        "once",
        event_key="workflow_completed:run-1",
    )
    assert first is not None
    assert second is None
    records, _ = await service.list(users["alice"], limit=10, offset=0)
    assert len(records) == 1


async def test_workflow_event_notifications_via_worker(db, users, api_settings):
    from tests.workflow_helpers import (
        grant,
        make_default_worker,
        seed_workflow,
        start_execution,
        step_spec,
    )

    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)

    notifier = NotificationService(db)
    worker = make_default_worker(db, api_settings)
    worker._notifier = notifier

    result = await worker.tick("worker-1")
    assert result.action == "workflow_completed"
    records, _ = await notifier.list(users["alice"], limit=10, offset=0)
    assert [record.type for record in records] == ["workflow_completed"]
