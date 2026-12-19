"""M12 proactive intelligence: grounded, deduplicated, bounded, never acting."""

from dataclasses import replace
from datetime import UTC, datetime, time, timedelta

from app.contracts import MemoryCreate, NotificationPreferencesUpdate, ProactivePreferencesUpdate
from app.integrations.google import CalendarEvent
from app.proactive.service import ProactiveService
from app.repositories import (
    approvals,
    automations,
    memories,
    notification_preferences,
    proactive,
    workflows,
)
from tests.signed import signed_headers
from tests.workflow_helpers import seed_workflow, start_execution, step_spec

SECRET = "dispatch-secret"
NOW = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)


class FakeNotifier:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def emit(self, user_id, type, title, body, **kwargs):
        self.events.append({"type": type, "title": title, "body": body, **kwargs})


def service(db, settings, *, notifier=None, calendar=None, clock=lambda: NOW):
    return ProactiveService(
        db=db,
        settings=settings,
        notifier=notifier,
        calendar_events=calendar,
        clock=clock,
    )


async def seed_approval(db, user_id, *, hours: int = 2):
    workflow, steps = await seed_workflow(db, user_id, [step_spec(1)])
    execution = await start_execution(db, user_id, workflow.id)
    async with db.transaction() as conn:
        return await approvals.create(
            conn,
            user_id=user_id,
            workflow_id=workflow.id,
            workflow_execution_id=execution.id,
            workflow_step_id=steps[0].id,
            step_execution_id=None,
            tool_id="system.get_current_time",
            tool_version="1.0.0",
            argument_hash="0" * 64,
            action_summary="Run time check",
            expires_at=datetime.now(UTC) + timedelta(hours=hours),
        )


async def seed_workflow_attention(db, user_id, status="failed"):
    workflow, _ = await seed_workflow(db, user_id, [step_spec(1)])
    async with db.connection() as conn:
        await workflows.set_status(conn, user_id, workflow.id, status)
    return workflow


async def seed_goal(db, user_id, content="Ship the launch plan", kind="goal"):
    async with db.connection() as conn:
        memory = await memories.create(conn, user_id, MemoryCreate(kind=kind, content=content))
        await conn.execute("alter table public.memories disable trigger memories_set_updated_at")
        await conn.execute(
            "update public.memories set updated_at = now() - interval '10 days' where id = $1",
            memory.id,
        )
        await conn.execute("alter table public.memories enable trigger memories_set_updated_at")
    return memory


async def seed_automation(db, user_id, *, hours: int = 2):
    workflow, _ = await seed_workflow(db, user_id, [step_spec(1)])
    async with db.connection() as conn:
        return await automations.create(
            conn,
            user_id,
            workflow_id=workflow.id,
            title="Daily check",
            description="",
            kind="recurring",
            schedule={"freq": "daily"},
            timezone="UTC",
            misfire_policy="skip",
            max_catch_up=1,
            next_run_at=datetime.now(UTC) + timedelta(hours=hours),
            ends_at=None,
        )


async def test_grounded_suggestions_have_reasons(db, users, api_settings):
    await seed_approval(db, users["alice"])
    await seed_workflow_attention(db, users["alice"])
    await seed_goal(db, users["alice"])
    await seed_automation(db, users["alice"])
    notifier = FakeNotifier()

    created, notified = await service(db, api_settings, notifier=notifier).generate(users["alice"])

    assert created == 4
    assert notified == 4
    async with db.connection() as conn:
        rows = await conn.fetch(
            "select category, reason, notified_at from public.proactive_suggestions "
            "where user_id = $1",
            users["alice"],
        )
    assert {row["category"] for row in rows} == {
        "approval_deadline",
        "workflow_attention",
        "goal_follow_up",
        "automation_upcoming",
    }
    assert all(row["reason"] for row in rows)
    assert all(row["notified_at"] is not None for row in rows)
    assert all(event["type"] == "proactive_suggestion" for event in notifier.events)


async def test_generation_is_deduplicated(db, users, api_settings):
    await seed_approval(db, users["alice"])
    notifier = FakeNotifier()
    proactive_service = service(db, api_settings, notifier=notifier)

    first, _ = await proactive_service.generate(users["alice"])
    second, notified_second = await proactive_service.generate(users["alice"])

    assert first == 1
    assert second == 0 and notified_second == 0
    assert len(notifier.events) == 1
    async with db.connection() as conn:
        count = await conn.fetchval(
            "select count(*) from public.proactive_suggestions where user_id = $1",
            users["alice"],
        )
    assert count == 1


async def test_master_switch_and_category_preferences(db, users, api_settings):
    await seed_approval(db, users["alice"])
    await seed_goal(db, users["alice"])
    async with db.transaction() as conn:
        await proactive.update_preferences(
            conn,
            users["alice"],
            ProactivePreferencesUpdate(approval_suggestions=False),
        )
    created, _ = await service(db, api_settings).generate(users["alice"])
    assert created == 1  # goal only

    async with db.transaction() as conn:
        await proactive.update_preferences(
            conn, users["alice"], ProactivePreferencesUpdate(enabled=False)
        )
    created, notified = await service(db, api_settings).generate(users["alice"])
    assert created == 0 and notified == 0


async def test_quiet_hours_suppress_notifications_not_suggestions(db, users, api_settings):
    await seed_approval(db, users["alice"])
    async with db.transaction() as conn:
        await proactive.update_preferences(
            conn,
            users["alice"],
            ProactivePreferencesUpdate(quiet_hours_start=time(0, 0), quiet_hours_end=time(23, 59)),
        )
    notifier = FakeNotifier()
    created, notified = await service(db, api_settings, notifier=notifier).generate(users["alice"])
    assert created == 1
    assert notified == 0
    assert notifier.events == []


async def test_daily_notification_cap(db, users, api_settings):
    await seed_approval(db, users["alice"])
    await seed_workflow_attention(db, users["alice"])
    await seed_goal(db, users["alice"])
    async with db.transaction() as conn:
        await proactive.update_preferences(
            conn, users["alice"], ProactivePreferencesUpdate(max_per_day=1)
        )
    notifier = FakeNotifier()
    created, notified = await service(db, api_settings, notifier=notifier).generate(users["alice"])
    assert created == 3
    assert notified == 1
    assert len(notifier.events) == 1


async def test_calendar_conflicts_and_failure_isolation(db, users, api_settings):
    async def overlapping(user_id):
        return [
            CalendarEvent(
                id="e1",
                summary="Design review",
                start="2026-12-20T09:00:00+00:00",
                end="2026-12-20T10:00:00+00:00",
            ),
            CalendarEvent(
                id="e2",
                summary="Standup",
                start="2026-12-20T09:30:00+00:00",
                end="2026-12-20T10:30:00+00:00",
            ),
        ]

    created, _ = await service(db, api_settings, calendar=overlapping).generate(users["alice"])
    assert created >= 1
    async with db.connection() as conn:
        categories = await conn.fetch(
            "select category from public.proactive_suggestions where user_id = $1",
            users["alice"],
        )
    assert "calendar_conflict" in {row["category"] for row in categories}

    async def broken(user_id):
        raise RuntimeError("calendar down")

    await seed_approval(db, users["alice"])
    created, _ = await service(db, api_settings, calendar=broken).generate(users["alice"])
    assert created == 1  # approval still generated despite calendar failure


async def test_cross_user_isolation(db, users, api_settings):
    await seed_approval(db, users["alice"])
    await service(db, api_settings).generate(users["bob"])
    async with db.connection() as conn:
        count = await conn.fetchval(
            "select count(*) from public.proactive_suggestions where user_id = $1",
            users["bob"],
        )
    assert count == 0


async def test_tick_is_bounded_and_marks_runs(db, users, api_settings):
    await seed_goal(db, users["alice"])
    await seed_goal(db, users["bob"])
    proactive_service = service(db, api_settings)
    first = await proactive_service.tick(limit=1)
    second = await proactive_service.tick(limit=1)
    assert first.users == 1
    assert second.users == 1
    async with db.connection() as conn:
        ran = await conn.fetchval(
            "select count(*) from public.proactive_preferences where last_run_at is not null"
        )
    assert ran == 2


async def test_push_category_preference_is_enforced(db, users, api_settings):
    async with db.connection() as conn:
        assert await notification_preferences.enabled_for(
            conn, users["alice"], "proactive_suggestion"
        )
        await notification_preferences.update(
            conn, users["alice"], NotificationPreferencesUpdate(proactive=False)
        )
        assert not await notification_preferences.enabled_for(
            conn, users["alice"], "proactive_suggestion"
        )


async def test_internal_tick_is_signed_and_generates(api_client_factory, api_settings, db, users):
    await seed_goal(db, users["alice"])
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        response = await api.post(
            "/internal/proactive/tick",
            headers=signed_headers(SECRET, path="/internal/proactive/tick"),
            json={},
        )
    assert response.status_code == 200
    assert response.json()["suggestions"] >= 1


async def test_suggestion_api_list_dismiss_and_preferences(
    client, db, users, auth_headers, fake_jwks, api_settings
):
    await seed_approval(db, users["alice"])
    await seed_approval(db, users["alice"])
    await service(db, api_settings).generate(users["alice"])
    headers = auth_headers(users["alice"])

    listed = await client.get("/v1/proactive/suggestions", headers=headers)
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 2
    first, second = items[0]["id"], items[1]["id"]

    dismissed = await client.post(f"/v1/proactive/suggestions/{first}/dismiss", headers=headers)
    assert dismissed.status_code == 204
    pending = (await client.get("/v1/proactive/suggestions", headers=headers)).json()
    assert [item["id"] for item in pending["items"]] == [second]
    history = (
        await client.get("/v1/proactive/suggestions?status=dismissed", headers=headers)
    ).json()
    assert [item["id"] for item in history["items"]] == [first]

    prefs = await client.get("/v1/proactive/preferences", headers=headers)
    assert prefs.status_code == 200
    assert prefs.json()["enabled"] is True
    updated = await client.patch(
        "/v1/proactive/preferences",
        headers=headers,
        json={"enabled": False, "max_per_day": 3},
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False
    assert updated.json()["max_per_day"] == 3

    bob = auth_headers(users["bob"])
    assert (
        await client.post(f"/v1/proactive/suggestions/{second}/dismiss", headers=bob)
    ).status_code == 404
