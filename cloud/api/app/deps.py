"""FastAPI dependencies shared by routers."""

import secrets
from typing import Annotated, Any

from fastapi import Depends, Header, Query, Request

from app.auth import AuthenticatedUser, get_current_user
from app.config import Settings, get_settings
from app.contracts.api import PaginationParams
from app.db import Database
from app.errors import ApiError, ErrorCode
from app.services.memory import MemoryService
from app.tools.gateway import ToolGateway
from app.tools.registry import ToolRegistry


def get_database(request: Request) -> Database:
    return request.app.state.database


DatabaseDep = Annotated[Database, Depends(get_database)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_memory_service(request: Request) -> MemoryService:
    service = getattr(request.app.state, "memory_service", None)
    if service is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "The memory service is not configured.")
    return service


MemoryServiceDep = Annotated[MemoryService, Depends(get_memory_service)]


def get_tool_registry(request: Request) -> ToolRegistry:
    registry = getattr(request.app.state, "tool_registry", None)
    if registry is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "The tool registry is not configured.")
    return registry


def get_tool_gateway(request: Request) -> ToolGateway:
    gateway = getattr(request.app.state, "tool_gateway", None)
    if gateway is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "The tool gateway is not configured.")
    return gateway


ToolRegistryDep = Annotated[ToolRegistry, Depends(get_tool_registry)]
ToolGatewayDep = Annotated[ToolGateway, Depends(get_tool_gateway)]


async def pagination(
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> PaginationParams:
    return PaginationParams(limit=limit, offset=offset)


PaginationDep = Annotated[PaginationParams, Depends(pagination)]


def get_workflow_service(request: Request):
    from app.workflows.service import WorkflowService

    service = getattr(request.app.state, "workflow_service", None)
    if not isinstance(service, WorkflowService):
        raise ApiError(
            503, ErrorCode.SERVICE_UNAVAILABLE, "The workflow service is not configured."
        )
    return service


def get_approval_service(request: Request):
    from app.workflows.approvals import ApprovalService

    service = getattr(request.app.state, "approval_service", None)
    if not isinstance(service, ApprovalService):
        raise ApiError(
            503, ErrorCode.SERVICE_UNAVAILABLE, "The approval service is not configured."
        )
    return service


def get_workflow_worker(request: Request):
    from app.workflows.worker import WorkflowWorker

    worker = getattr(request.app.state, "workflow_worker", None)
    if not isinstance(worker, WorkflowWorker):
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "The workflow worker is not configured.")
    return worker


WorkflowServiceDep = Annotated[Any, Depends(get_workflow_service)]
ApprovalServiceDep = Annotated[Any, Depends(get_approval_service)]
WorkflowWorkerDep = Annotated[Any, Depends(get_workflow_worker)]


def require_internal_worker(
    request: Request, x_worker_token: Annotated[str | None, Header()] = None
) -> None:
    """Shared-secret auth for the internal worker endpoint."""
    settings = getattr(request.app.state, "settings", None)
    expected = settings.internal_worker_secret if settings is not None else ""
    if (
        not expected
        or x_worker_token is None
        or not secrets.compare_digest(x_worker_token, expected)
    ):
        raise ApiError(401, ErrorCode.UNAUTHORIZED, "Invalid worker credentials")
