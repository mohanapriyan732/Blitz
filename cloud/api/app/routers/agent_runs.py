"""Durable multi-agent runs: create, inspect, resume, cancel.

Ticks are driven by the signed internal endpoint, never by this router.
"""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.contracts import (
    AgentRunCreate,
    AgentRunResponse,
    AgentRunResume,
    Page,
)
from app.deps import AgentOrchestratorDep, CurrentUser, PaginationDep
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/agents/runs", tags=["agents"], dependencies=[Depends(enforce_rate_limit)]
)


@router.post("", response_model=AgentRunResponse, status_code=201)
async def create_agent_run(
    payload: AgentRunCreate, user: CurrentUser, service: AgentOrchestratorDep
) -> AgentRunResponse:
    return await service.create_run(user.id, payload.request)


@router.get("", response_model=Page[AgentRunResponse])
async def list_agent_runs(
    user: CurrentUser, service: AgentOrchestratorDep, page: PaginationDep
) -> Page[AgentRunResponse]:
    items, has_more = await service.list_runs(user.id, limit=page.limit, offset=page.offset)
    return Page(items=items, limit=page.limit, offset=page.offset, has_more=has_more)


@router.get("/{run_id}", response_model=AgentRunResponse)
async def get_agent_run(
    run_id: UUID, user: CurrentUser, service: AgentOrchestratorDep
) -> AgentRunResponse:
    return await service.get(user.id, run_id)


@router.post("/{run_id}/cancel", response_model=AgentRunResponse)
async def cancel_agent_run(
    run_id: UUID, user: CurrentUser, service: AgentOrchestratorDep
) -> AgentRunResponse:
    return await service.cancel(user.id, run_id)


@router.post("/{run_id}/resume", response_model=AgentRunResponse)
async def resume_agent_run(
    run_id: UUID,
    payload: AgentRunResume,
    user: CurrentUser,
    service: AgentOrchestratorDep,
) -> AgentRunResponse:
    """Provide the answer a waiting agent asked for; the next tick continues."""
    return await service.resume(user.id, run_id, payload.answer)
