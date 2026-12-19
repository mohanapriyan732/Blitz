"""Internal endpoints: signed dispatch to the durable scheduler/worker.

All internal calls use the HMAC-SHA256 protocol (timestamp, nonce, body digest,
signature and durable replay protection) - never user JWTs or static tokens.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.contracts import (
    AgentTickResponse,
    DispatchResponse,
    OpsMetricsResponse,
    ProactiveTickResponse,
    ProjectTickResponse,
    PushTickResponse,
    WorkerTickResponse,
)
from app.deps import (
    AgentOrchestratorDep,
    OpsDep,
    ProactiveServiceDep,
    ProjectServiceDep,
    PushServiceDep,
    RetentionDep,
    SchedulerDep,
    WorkflowWorkerDep,
    enforce_internal_rate_limit,
    require_dispatched,
)

router = APIRouter(
    prefix="/internal",
    tags=["internal"],
    dependencies=[Depends(require_dispatched), Depends(enforce_internal_rate_limit)],
)


@router.post(
    "/worker/tick",
    response_model=WorkerTickResponse,
)
async def worker_tick(
    worker: WorkflowWorkerDep,
    x_worker_id: Annotated[str | None, Header(max_length=100)] = None,
) -> WorkerTickResponse:
    """Execute at most one bounded workflow step and return what happened."""
    result = await worker.tick(x_worker_id or f"worker-{uuid.uuid4().hex[:8]}")
    return WorkerTickResponse(
        claimed=result.claimed,
        recovered=result.recovered,
        workflow_execution_id=result.workflow_execution_id,
        step_id=result.step_id,
        action=result.action,
        tool_status=result.tool_status,
    )


@router.post(
    "/dispatch/tick",
    response_model=DispatchResponse,
)
async def dispatch_tick(
    scheduler: SchedulerDep,
    x_worker_id: Annotated[str | None, Header(max_length=100)] = None,
) -> DispatchResponse:
    """Claim due automations and create bounded durable work."""
    return await scheduler.dispatch(worker_id=x_worker_id or "dispatcher")


@router.post(
    "/push/tick",
    response_model=PushTickResponse,
)
async def push_tick(push: PushServiceDep) -> PushTickResponse:
    """Deliver at most one bounded batch of queued push notifications."""
    return await push.tick()


@router.post(
    "/proactive/tick",
    response_model=ProactiveTickResponse,
)
async def proactive_tick(proactive: ProactiveServiceDep) -> ProactiveTickResponse:
    """Generate bounded, grounded suggestions for users whose run is stale."""
    return await proactive.tick()


@router.post(
    "/agents/tick",
    response_model=AgentTickResponse,
)
async def agents_tick(orchestrator: AgentOrchestratorDep) -> AgentTickResponse:
    """Advance bounded agent runs by one durable step each."""
    return await orchestrator.tick()


@router.post(
    "/projects/tick",
    response_model=ProjectTickResponse,
)
async def projects_tick(projects_service: ProjectServiceDep) -> ProjectTickResponse:
    """Advance bounded projects by at most one durable action each."""
    return await projects_service.tick()


@router.get(
    "/ops/metrics",
    response_model=OpsMetricsResponse,
)
async def ops_metrics(ops: OpsDep) -> OpsMetricsResponse:
    return OpsMetricsResponse(**(await ops.metrics()).__dict__)


@router.post("/retention/run")
async def run_retention(retention: RetentionDep) -> dict:
    """Conservative retention pass; invoked by the future scheduler."""
    return (await retention.apply()).__dict__
