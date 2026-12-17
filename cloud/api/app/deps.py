"""FastAPI dependencies shared by routers."""

from typing import Annotated

from fastapi import Depends, Query, Request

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
