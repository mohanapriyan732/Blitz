"""Authenticated M4C API endpoints (real PostgreSQL)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from tests.signed import signed_headers
from tests.workflow_helpers import grant, seed_workflow, step_spec

SECRET = "api-dispatch-secret"


async def _workflow(db, user_id):
    await grant(db, user_id, "system.get_current_time")
    workflow, _ = await seed_workflow(db, user_id, [step_spec(1)])
    return workflow


async def test_automation_endpoints_require_auth(client):
    assert (await client.get("/v1/automations")).status_code == 401
    assert (await client.post("/v1/automations", json={})).status_code == 401


async def test_automation_crud_via_api(client, db, users, auth_headers, fake_jwks):
    workflow = await _workflow(db, users["alice"])
    headers = auth_headers(users["alice"])
    when = (datetime.now(UTC) - timedelta(seconds=30)).isoformat()
    created = await client.post(
        "/v1/automations",
        headers=headers,
        json={
            "title": "API automation",
            "workflow_id": str(workflow.id),
            "schedule": {"freq": "once", "scheduled_at": when},
            "timezone": "UTC",
        },
    )
    assert created.status_code == 201
    automation_id = created.json()["id"]

    assert len((await client.get("/v1/automations", headers=headers)).json()["items"]) == 1
    assert (
        await client.get(f"/v1/automations/{automation_id}", headers=headers)
    ).status_code == 200
    assert (await client.post(f"/v1/automations/{automation_id}/pause", headers=headers)).json()[
        "status"
    ] == "paused"
    assert (await client.post(f"/v1/automations/{automation_id}/resume", headers=headers)).json()[
        "status"
    ] == "active"

    updated = await client.put(
        f"/v1/automations/{automation_id}",
        headers=headers,
        json={
            "schedule": {"freq": "daily", "hour": 12, "minute": 0},
            "timezone": "Europe/London",
            "misfire_policy": "coalesce",
            "max_catch_up": 2,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["timezone"] == "Europe/London"

    assert (
        await client.post(f"/v1/automations/{automation_id}/cancel", headers=headers)
    ).status_code == 204
    assert (await client.get(f"/v1/automations/{automation_id}", headers=headers)).json()[
        "status"
    ] == "cancelled"


async def test_automation_cross_user(client, db, users, auth_headers, fake_jwks):
    workflow = await _workflow(db, users["alice"])
    created = await client.post(
        "/v1/automations",
        headers=auth_headers(users["alice"]),
        json={
            "title": "Private",
            "workflow_id": str(workflow.id),
            "schedule": {"freq": "daily", "hour": 12},
            "timezone": "UTC",
        },
    )
    automation_id = created.json()["id"]
    bob = auth_headers(users["bob"])
    assert (await client.get(f"/v1/automations/{automation_id}", headers=bob)).status_code == 404
    assert (
        await client.post(f"/v1/automations/{automation_id}/pause", headers=bob)
    ).status_code == 404
    assert (await client.get("/v1/automations", headers=bob)).json()["items"] == []

    unknown = await client.post(
        "/v1/automations",
        headers=auth_headers(users["bob"]),
        json={
            "title": "Foreign workflow",
            "workflow_id": str(workflow.id),
            "schedule": {"freq": "daily", "hour": 12},
            "timezone": "UTC",
        },
    )
    assert unknown.status_code == 404


async def test_retention_endpoint_is_post_only(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        get_response = await api.get(
            "/internal/retention/run",
            headers=signed_headers(SECRET, path="/internal/retention/run", method="GET"),
        )
        assert get_response.status_code == 405


async def test_notification_endpoints(client, db, users, auth_headers, fake_jwks):
    from app.services.notifications import NotificationService

    service = NotificationService(db)
    notification_id = await service.emit(
        users["alice"], "workflow_completed", "Finished", "all good"
    )
    headers = auth_headers(users["alice"])
    listing = await client.get("/v1/notifications", headers=headers)
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 1

    detail = await client.get(f"/v1/notifications/{notification_id}", headers=headers)
    assert detail.json()["title"] == "Finished"
    marked = await client.post(f"/v1/notifications/{notification_id}/read", headers=headers)
    assert marked.json()["read_at"] is not None

    all_read = await client.post("/v1/notifications/read-all", headers=headers)
    assert all_read.json()["marked"] == 0
    assert (
        await client.get(f"/v1/notifications/{notification_id}", headers=auth_headers(users["bob"]))
    ).status_code == 404


async def test_device_command_endpoints(client, db, users, auth_headers, fake_jwks):
    async with db.connection() as conn:
        device = await conn.fetchrow(
            """
            insert into public.devices (user_id, device_name, fcm_token)
            values ($1, 'Pixel', 'fcm-api-device') returning id
            """,
            users["alice"],
        )
    headers = auth_headers(users["alice"])
    created = await client.post(
        "/v1/devices/commands",
        headers=headers,
        json={
            "device_id": str(device["id"]),
            "tool_id": "device.reminder.create",
            "payload": {"title": " hydrate "},
            "idempotency_key": "api-cmd-1",
        },
    )
    assert created.status_code == 201
    command_id = created.json()["id"]
    assert created.json()["status"] == "pending"

    listing = await client.get(f"/v1/devices/commands?device_id={device['id']}", headers=headers)
    assert len(listing.json()["items"]) == 1

    poll = await client.post(f"/v1/devices/commands/poll?device_id={device['id']}", headers=headers)
    assert poll.json()[0]["status"] == "claimed"

    acked = await client.post(
        f"/v1/devices/commands/{command_id}/ack?device_id={device['id']}",
        headers=headers,
        json={"result": {"reminder_id": "os-1"}},
    )
    assert acked.status_code == 200
    assert acked.json()["status"] == "acked"


async def test_ops_and_retention_signed(api_client_factory, api_settings):
    settings = replace(api_settings, dispatch_hmac_secret=SECRET)
    async with api_client_factory(settings=settings) as api:
        metrics = await api.get(
            "/internal/ops/metrics",
            headers=signed_headers(SECRET, path="/internal/ops/metrics", method="GET"),
        )
        assert metrics.status_code == 200, metrics.text
        body = metrics.json()
        assert set(body) == {
            "due_schedules",
            "pending_occurrences",
            "pending_workflows",
            "expired_leases",
            "retry_backlog",
            "failed_workflows",
            "pending_notifications",
            "pending_device_commands",
            "queued_push_deliveries",
            "failed_push_deliveries",
            "agent_runs_active",
            "projects_active",
            "pending_approvals",
            "proactive_pending",
            "provider_failures_24h",
        }
        retention = await api.post(
            "/internal/retention/run",
            headers=signed_headers(SECRET, path="/internal/retention/run"),
            json={},
        )
        assert retention.status_code == 200
