"""Durable workflow worker: execution, retries, leases, recovery, approvals."""

import asyncio
from datetime import UTC, datetime, timedelta

from app.errors import ApiError
from app.repositories import approvals, workflow_executions
from app.tools.base import (
    ToolExecutionFailure,
    ToolFailureCategory,
    ToolPermissionTier,
)
from app.workflows.approvals import ApprovalService
from tests.fakes import echo_definition, echo_executor
from tests.workflow_helpers import (
    grant,
    make_default_worker,
    make_worker,
    seed_workflow,
    start_execution,
    step_spec,
)


async def _step_rows(db, workflow_id):
    async with db.connection() as conn:
        return await conn.fetch(
            """
            select sequence_number, status, attempt_count, last_error_category
              from public.workflow_steps
             where workflow_id = $1
             order by sequence_number
            """,
            workflow_id,
        )


async def _execution(db, workflow_id):
    async with db.connection() as conn:
        return await conn.fetchrow(
            """
            select * from public.workflow_executions
             where workflow_id = $1
             order by created_at desc
             limit 1
            """,
            workflow_id,
        )


async def test_single_step_execution_completes_workflow(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    worker = make_default_worker(db, api_settings)

    result = await worker.tick("worker-1")

    assert result.claimed is True
    assert result.action == "workflow_completed"
    steps = await _step_rows(db, workflow.id)
    assert steps[0]["status"] == "completed"
    execution = await _execution(db, workflow.id)
    assert execution["status"] == "completed"
    assert execution["lease_token"] is None
    async with db.connection() as conn:
        assert (
            await conn.fetchval(
                "select count(*) from public.tool_execution_records where user_id = $1",
                users["alice"],
            )
            == 1
        )
        assert (
            await conn.fetchval("select status from public.workflows where id = $1", workflow.id)
            == "completed"
        )


async def test_multi_step_execution_is_ordered(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(
        db,
        users["alice"],
        [step_spec(1), step_spec(2, depends_on=[1])],
    )
    await start_execution(db, users["alice"], workflow.id)
    worker = make_default_worker(db, api_settings)

    first = await worker.tick("worker-1")
    second = await worker.tick("worker-1")

    assert first.step_id is not None
    assert second.action == "workflow_completed"
    steps = await _step_rows(db, workflow.id)
    assert [step["status"] for step in steps] == ["completed", "completed"]
    assert (await _execution(db, workflow.id))["status"] == "completed"


async def test_permanent_failure_fails_step_and_workflow(db, users, api_settings):
    async def failing(context, arguments):
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "Tool refused")

    workflow, _ = await seed_workflow(
        db, users["alice"], [step_spec(1, tool_id="test.fail", arguments={"text": "hi"})]
    )
    await grant(db, users["alice"], "test.fail")
    await start_execution(db, users["alice"], workflow.id)
    worker = make_worker(db, api_settings, (echo_definition(tool_id="test.fail"), failing))

    result = await worker.tick("worker-1")

    assert result.action == "workflow_failed"
    steps = await _step_rows(db, workflow.id)
    assert steps[0]["status"] == "failed"
    execution = await _execution(db, workflow.id)
    assert execution["status"] == "failed"
    async with db.connection() as conn:
        assert (
            await conn.fetchval("select status from public.workflows where id = $1", workflow.id)
            == "failed"
        )


async def test_transient_failure_retries_then_succeeds(db, users, api_settings):
    calls = {"count": 0}

    async def flaky(context, arguments):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ToolExecutionFailure(ToolFailureCategory.TEMPORARY, "Temporary hiccup")
        return await echo_executor(context, arguments)

    await grant(db, users["alice"], "test.flaky")
    workflow, _ = await seed_workflow(
        db, users["alice"], [step_spec(1, tool_id="test.flaky", arguments={"text": "hi"})]
    )
    await start_execution(db, users["alice"], workflow.id)
    worker = make_worker(db, api_settings, (echo_definition(tool_id="test.flaky"), flaky))

    first = await worker.tick("worker-1")
    assert first.action == "retry_scheduled", await _step_rows(db, workflow.id)
    async with db.connection() as conn:
        await conn.execute(
            """
            update public.workflow_steps
               set next_retry_at = now() - interval '1 second'
             where workflow_id = $1
            """,
            workflow.id,
        )

    second = await worker.tick("worker-1")
    assert second.action == "workflow_completed"
    assert calls["count"] == 2
    assert (await _step_rows(db, workflow.id))[0]["status"] == "completed"


async def test_pause_blocks_and_resume_allows(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    worker = make_default_worker(db, api_settings)

    async with db.connection() as conn:
        await conn.execute(
            "update public.workflows set status = 'paused' where id = $1", workflow.id
        )
        await conn.execute(
            "update public.workflow_executions set status = 'paused' where workflow_id = $1",
            workflow.id,
        )
    assert (await worker.tick("worker-1")).claimed is False

    async with db.connection() as conn:
        await conn.execute(
            "update public.workflows set status = 'running' where id = $1", workflow.id
        )
        await conn.execute(
            "update public.workflow_executions set status = 'running' where workflow_id = $1",
            workflow.id,
        )
    assert (await worker.tick("worker-1")).action == "workflow_completed"


async def test_cancellation_prevents_execution(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    async with db.connection() as conn:
        await conn.execute(
            "update public.workflows set status = 'cancelled' where id = $1", workflow.id
        )
        await conn.execute(
            "update public.workflow_steps set status = 'cancelled' where workflow_id = $1",
            workflow.id,
        )
        await conn.execute(
            "update public.workflow_executions set status = 'cancelled' where workflow_id = $1",
            workflow.id,
        )
    worker = make_default_worker(db, api_settings)
    assert (await worker.tick("worker-1")).claimed is False
    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.tool_execution_records") == 0


async def test_permission_revocation_between_steps_fails_workflow(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(
        db, users["alice"], [step_spec(1), step_spec(2, depends_on=[1])]
    )
    await start_execution(db, users["alice"], workflow.id)
    worker = make_default_worker(db, api_settings)

    await worker.tick("worker-1")
    async with db.connection() as conn:
        await conn.execute(
            """
            update public.tool_permissions
               set revoked_at = now()
             where user_id = $1 and tool_id = $2
            """,
            users["alice"],
            "system.get_current_time",
        )

    result = await worker.tick("worker-1")
    assert result.action == "workflow_failed"
    steps = await _step_rows(db, workflow.id)
    assert [step["status"] for step in steps] == ["completed", "failed"]


async def test_concurrent_workers_claim_once(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    worker = make_default_worker(db, api_settings)

    results = await asyncio.gather(worker.tick("worker-a"), worker.tick("worker-b"))

    assert sum(1 for result in results if result.claimed) == 1
    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.step_executions") == 1
        assert await conn.fetchval("select count(*) from public.tool_execution_records") == 1


async def test_duplicate_tick_after_completion_does_nothing(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    worker = make_default_worker(db, api_settings)

    assert (await worker.tick("worker-1")).claimed is True
    assert (await worker.tick("worker-1")).claimed is False


# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------


async def _simulate_crashed_attempt(
    db, users, workflow_id, *, attempt=1, key_suffix="crash", tool_record=None
):
    """Create an expired running attempt for step 1 as a crashed worker would."""
    async with db.connection() as conn:
        step = await conn.fetchrow(
            "select * from public.workflow_steps where workflow_id = $1 and sequence_number = 1",
            workflow_id,
        )
        execution = await conn.fetchrow(
            "select * from public.workflow_executions where workflow_id = $1", workflow_id
        )
        await conn.execute(
            """
            update public.workflow_steps
               set status = 'running', attempt_count = $2
             where id = $1
            """,
            step["id"],
            attempt,
        )
        await conn.execute(
            """
            update public.workflow_executions
               set lease_owner = 'dead-worker',
                   lease_token = gen_random_uuid(),
                   lease_expires_at = now() - interval '1 minute'
             where id = $1
            """,
            execution["id"],
        )
        key = f"wf:{execution['id']}:{step['id']}:{attempt}"
        await conn.execute(
            """
            insert into public.step_executions
                (workflow_execution_id, workflow_step_id, user_id, attempt_number,
                 idempotency_key, status, lease_owner, lease_token, lease_expires_at)
            values ($1, $2, $3, $4, $5, 'running', 'dead-worker', gen_random_uuid(),
                    now() - interval '1 minute')
            """,
            execution["id"],
            step["id"],
            users["alice"],
            attempt,
            key,
        )
        if tool_record is not None:
            status, error = tool_record
            await conn.execute(
                """
                insert into public.tool_execution_records
                    (user_id, request_id, tool_id, tool_version, idempotency_key,
                     argument_hash, permission_decision, status, error_category,
                     started_at, finished_at, duration_ms)
                values ($1, gen_random_uuid(), $2, '1.0.0', $3, $4, 'allowed', $5, $6,
                        now(), case when $5 = 'running' then null else now() end, 1)
                """,
                users["alice"],
                step["tool_id"],
                key,
                step["argument_hash"],
                status,
                error,
            )
        return key


async def test_recovery_before_tool_call_retries(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    await _simulate_crashed_attempt(db, users, workflow.id)
    worker = make_default_worker(db, api_settings)

    recovered = await worker.recover_expired_leases(limit=5)
    assert recovered == 1
    async with db.connection() as conn:
        await conn.execute(
            """
            update public.workflow_steps
               set next_retry_at = now() - interval '1 second'
             where workflow_id = $1
            """,
            workflow.id,
        )

    result = await worker.tick("worker-1")
    assert result.claimed is True
    assert (await _step_rows(db, workflow.id))[0]["status"] == "completed"


async def test_recovery_adopts_completed_tool_result(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    await _simulate_crashed_attempt(db, users, workflow.id, tool_record=("succeeded", None))
    worker = make_default_worker(db, api_settings)

    await worker.recover_expired_leases(limit=5)

    steps = await _step_rows(db, workflow.id)
    assert steps[0]["status"] == "completed"
    execution = await _execution(db, workflow.id)
    assert execution["status"] == "completed"


async def test_recovery_of_ambiguous_outcome_fails_safely(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    await _simulate_crashed_attempt(db, users, workflow.id, tool_record=("running", None))
    worker = make_default_worker(db, api_settings)

    await worker.recover_expired_leases(limit=5)

    steps = await _step_rows(db, workflow.id)
    assert steps[0]["status"] == "failed"
    execution = await _execution(db, workflow.id)
    assert execution["status"] == "failed"
    # No blind re-execution of the ambiguous action.
    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.tool_execution_records") == 1


async def test_stale_worker_completion_is_fenced(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    async with db.connection() as conn:
        execution = await conn.fetchrow(
            "select * from public.workflow_executions where workflow_id = $1", workflow.id
        )
        step = await conn.fetchrow(
            "select * from public.workflow_steps where workflow_id = $1", workflow.id
        )
        attempt = await workflow_executions.create_step_execution(
            conn,
            workflow_execution_id=execution["id"],
            workflow_step_id=step["id"],
            user_id=users["alice"],
            attempt_number=1,
            idempotency_key=f"wf:{execution['id']}:{step['id']}:1",
            lease_owner="worker-1",
            lease_expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        old_token = attempt.lease_token
        # A newer worker takes over the same attempt row's lease.
        await conn.execute(
            "update public.step_executions set lease_token = gen_random_uuid() where id = $1",
            attempt.id,
        )
        completed = await workflow_executions.complete_step_execution(
            conn, attempt.id, old_token, tool_execution_id=None
        )
    assert completed is False


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------


async def _approval_workflow(db, users, api_settings):
    await grant(db, users["alice"], "test.sensitive")
    workflow, _ = await seed_workflow(
        db,
        users["alice"],
        [
            step_spec(
                1,
                tool_id="test.sensitive",
                arguments={"text": "hi"},
                requires_approval=True,
            )
        ],
    )
    await start_execution(db, users["alice"], workflow.id)
    worker = make_worker(
        db,
        api_settings,
        (
            echo_definition(tool_id="test.sensitive", permission=ToolPermissionTier.SENSITIVE),
            echo_executor,
        ),
    )
    return workflow, worker


async def test_sensitive_step_waits_for_approval_then_executes(db, users, api_settings):
    workflow, worker = await _approval_workflow(db, users, api_settings)

    first = await worker.tick("worker-1")
    assert first.claimed is False
    steps = await _step_rows(db, workflow.id)
    assert steps[0]["status"] == "waiting_approval"
    async with db.connection() as conn:
        approval = await conn.fetchrow(
            "select * from public.approval_requests where workflow_id = $1", workflow.id
        )
    assert approval["status"] == "pending"

    service = ApprovalService(db)
    await service.decide(users["alice"], approval["id"], approve=True)

    second = await worker.tick("worker-1")
    assert second.action == "workflow_completed"
    async with db.connection() as conn:
        consumed = await conn.fetchrow(
            "select status, decided_by, consumed_at from public.approval_requests where id = $1",
            approval["id"],
        )
    assert consumed["status"] == "consumed"
    assert consumed["decided_by"] == users["alice"]
    assert consumed["consumed_at"] is not None


async def test_denied_approval_fails_workflow(db, users, api_settings):
    workflow, worker = await _approval_workflow(db, users, api_settings)
    await worker.tick("worker-1")
    async with db.connection() as conn:
        approval = await conn.fetchrow(
            "select * from public.approval_requests where workflow_id = $1", workflow.id
        )
    service = ApprovalService(db)
    await service.decide(users["alice"], approval["id"], approve=False)

    assert (await _execution(db, workflow.id))["status"] == "failed"
    assert (await _step_rows(db, workflow.id))[0]["status"] == "failed"
    async with db.connection() as conn:
        assert (
            await conn.fetchval("select status from public.workflows where id = $1", workflow.id)
            == "failed"
        )


# ---------------------------------------------------------------------------
# Review regressions: consumed approval, live-lease recovery
# ---------------------------------------------------------------------------


async def test_consumed_approval_never_authorizes_execution(db, users, api_settings):
    workflow, worker = await _approval_workflow(db, users, api_settings)
    await worker.tick("worker-1")  # creates the pending approval
    async with db.connection() as conn:
        approval = await conn.fetchrow(
            "select * from public.approval_requests where workflow_id = $1", workflow.id
        )
        # Simulate: approval consumed, then the process crashed before the tool
        # ran; the step is runnable again after recovery.
        await conn.execute(
            """
            update public.approval_requests
               set status = 'consumed', consumed_at = now()
             where id = $1
            """,
            approval["id"],
        )
        await conn.execute(
            "update public.workflow_steps set status = 'ready' where id = $1",
            approval["workflow_step_id"],
        )
        await conn.execute(
            "update public.workflow_executions set status = 'running' where id = $1",
            approval["workflow_execution_id"],
        )

    result = await worker.tick("worker-1")

    assert result.claimed is False
    async with db.connection() as conn:
        assert (
            await conn.fetchval(
                """
                select count(*) from public.tool_execution_records
                 where tool_id = 'test.sensitive'
                """
            )
            == 0
        )
        assert (
            await conn.fetchval("select status from public.workflows where id = $1", workflow.id)
            == "failed"
        )


async def test_recovery_does_not_touch_a_live_workers_lease(db, users, api_settings):
    await grant(db, users["alice"], "system.get_current_time")
    workflow, _ = await seed_workflow(db, users["alice"], [step_spec(1)])
    await start_execution(db, users["alice"], workflow.id)
    await _simulate_crashed_attempt(db, users, workflow.id)
    async with db.connection() as conn:
        # A newer worker has already claimed the run with a fresh lease.
        await conn.execute(
            """
            update public.workflow_executions
               set lease_owner = 'new-worker',
                   lease_token = gen_random_uuid(),
                   lease_expires_at = now() + interval '5 minutes'
             where workflow_id = $1
            """,
            workflow.id,
        )
    worker = make_default_worker(db, api_settings)

    await worker.recover_expired_leases(limit=5)

    async with db.connection() as conn:
        execution = await conn.fetchrow(
            "select lease_owner from public.workflow_executions where workflow_id = $1",
            workflow.id,
        )
        step = await conn.fetchrow(
            "select status from public.workflow_steps where workflow_id = $1", workflow.id
        )
        attempt = await conn.fetchrow(
            "select status from public.step_executions where user_id = $1", users["alice"]
        )
    assert execution["lease_owner"] == "new-worker"
    assert step["status"] == "running"  # recovery did not advance it
    assert attempt["status"] == "failed"  # only the stale attempt was retired


async def test_concurrent_approval_decisions_are_single_use(db, users, api_settings):
    workflow, worker = await _approval_workflow(db, users, api_settings)
    await worker.tick("worker-1")  # creates the pending approval
    async with db.connection() as conn:
        approval = await conn.fetchrow(
            "select * from public.approval_requests where workflow_id = $1", workflow.id
        )
    service = ApprovalService(db)

    async def decide(approve: bool):
        try:
            return await service.decide(users["alice"], approval["id"], approve=approve)
        except ApiError as exc:
            return exc

    results = await asyncio.gather(decide(True), decide(True))

    successes = [result for result in results if not isinstance(result, ApiError)]
    conflicts = [result for result in results if isinstance(result, ApiError)]
    assert len(successes) == 1
    assert len(conflicts) == 1
    assert conflicts[0].status_code == 409

    async with db.connection() as conn:
        persisted = await conn.fetchrow(
            "select status, decided_by from public.approval_requests where id = $1",
            approval["id"],
        )
        decision_count = await conn.fetchval(
            """
            select count(*) from public.approval_requests
             where id = $1 and status in ('approved', 'denied')
            """,
            approval["id"],
        )
    assert persisted["status"] == "approved"
    assert persisted["decided_by"] == users["alice"]
    assert decision_count == 1

    # The gateway consumes the approval exactly once during the step.
    tick = await worker.tick("worker-1")
    assert tick.action == "workflow_completed"
    async with db.connection() as conn:
        consumed = await approvals.consume(
            conn, users["alice"], approval["id"], argument_hash=approval["argument_hash"]
        )
        executions = await conn.fetchval(
            "select count(*) from public.tool_execution_records where tool_id = 'test.sensitive'"
        )
    assert consumed is False  # already consumed
    assert executions == 1  # no duplicate tool execution

    assert (await worker.tick("worker-1")).claimed is False
    async with db.connection() as conn:
        assert (
            await conn.fetchval(
                """
                select count(*) from public.tool_execution_records
                 where tool_id = 'test.sensitive'
                """
            )
            == 1
        )
