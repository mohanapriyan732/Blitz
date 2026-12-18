"""Internal worker endpoints.

Authenticated by a shared worker secret (never a user JWT) and separated from
the public API. M4C invokes this from the scheduler.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.contracts import WorkerTickResponse
from app.deps import WorkflowWorkerDep, require_internal_worker

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post(
    "/worker/tick",
    response_model=WorkerTickResponse,
    dependencies=[Depends(require_internal_worker)],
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
