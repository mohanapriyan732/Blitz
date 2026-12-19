"""FastAPI dependencies shared by routers."""

from typing import Annotated, Any

from fastapi import Depends, Query, Request

from app.agents.orchestrator import AgentOrchestrator
from app.auth import AuthenticatedUser, get_current_user
from app.config import Settings, get_settings
from app.contracts.api import PaginationParams
from app.db import Database
from app.errors import ApiError, ErrorCode
from app.integrations.service import IntegrationService
from app.planning.service import PlanningService
from app.privacy.service import PrivacyService
from app.proactive.service import ProactiveService
from app.projects.service import ProjectService
from app.services.memory import MemoryService
from app.services.push import PushService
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


def get_push_service(request: Request) -> PushService:
    service = getattr(request.app.state, "push_service", None)
    if service is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Push delivery is not configured.")
    return service


PushServiceDep = Annotated[PushService, Depends(get_push_service)]


def get_integration_service(request: Request) -> IntegrationService:
    service = getattr(request.app.state, "integration_service", None)
    if service is None:
        raise ApiError(
            503, ErrorCode.SERVICE_UNAVAILABLE, "The integration service is not configured."
        )
    return service


IntegrationServiceDep = Annotated[IntegrationService, Depends(get_integration_service)]


def get_planning_service(request: Request) -> PlanningService:
    service = getattr(request.app.state, "planning_service", None)
    if service is None:
        raise ApiError(
            503, ErrorCode.SERVICE_UNAVAILABLE, "The planning service is not configured."
        )
    return service


PlanningServiceDep = Annotated[PlanningService, Depends(get_planning_service)]


def get_proactive_service(request: Request) -> ProactiveService:
    service = getattr(request.app.state, "proactive_service", None)
    if service is None:
        raise ApiError(
            503, ErrorCode.SERVICE_UNAVAILABLE, "Proactive intelligence is not configured."
        )
    return service


ProactiveServiceDep = Annotated[ProactiveService, Depends(get_proactive_service)]


def get_agent_orchestrator(request: Request) -> AgentOrchestrator:
    service = getattr(request.app.state, "agent_orchestrator", None)
    if service is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Agent orchestration is not configured.")
    return service


AgentOrchestratorDep = Annotated[AgentOrchestrator, Depends(get_agent_orchestrator)]


def get_project_service(request: Request) -> ProjectService:
    service = getattr(request.app.state, "project_service", None)
    if service is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Project service is not configured.")
    return service


ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]


def get_privacy_service(request: Request) -> PrivacyService:
    service = getattr(request.app.state, "privacy_service", None)
    if service is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Privacy service is not configured.")
    return service


PrivacyServiceDep = Annotated[PrivacyService, Depends(get_privacy_service)]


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


def get_scheduler(request: Request):
    from app.scheduling.service import SchedulerService

    service = getattr(request.app.state, "scheduler", None)
    if not isinstance(service, SchedulerService):
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Scheduler is not configured")
    return service


def get_ops(request: Request):
    from app.scheduling.ops import OpsService

    service = getattr(request.app.state, "ops", None)
    if not isinstance(service, OpsService):
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Ops service is not configured")
    return service


def get_device_command_service(request: Request):
    from app.services.device_commands import DeviceCommandService

    service = getattr(request.app.state, "device_command_service", None)
    if not isinstance(service, DeviceCommandService):
        raise ApiError(
            503, ErrorCode.SERVICE_UNAVAILABLE, "Device command service is not configured"
        )
    return service


SchedulerDep = Annotated[Any, Depends(get_scheduler)]
OpsDep = Annotated[Any, Depends(get_ops)]
DeviceCommandServiceDep = Annotated[Any, Depends(get_device_command_service)]


def get_notification_service(request: Request):
    from app.services.notifications import NotificationService

    service = getattr(request.app.state, "notification_service", None)
    if not isinstance(service, NotificationService):
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Notification service is not configured")
    return service


NotificationServiceDep = Annotated[Any, Depends(get_notification_service)]


def get_retention(request: Request):
    from app.scheduling.retention import RetentionService

    service = getattr(request.app.state, "retention", None)
    if not isinstance(service, RetentionService):
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "Retention is not configured")
    return service


RetentionDep = Annotated[Any, Depends(get_retention)]


async def require_dispatched(request: Request) -> None:
    """HMAC + timestamp + nonce verification for internal dispatch endpoints."""
    from app.security.hmac import verify_dispatch_request

    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise ApiError(
            503,
            ErrorCode.SERVICE_UNAVAILABLE,
            "Internal dispatch is not configured",
        )
    await verify_dispatch_request(request, settings)


async def enforce_internal_rate_limit(request: Request) -> None:
    """Per-caller rate limit for internal endpoints (no user JWT available)."""
    from app.rate_limit import InMemoryFixedWindowRateLimiter

    limiter: InMemoryFixedWindowRateLimiter = request.app.state.rate_limiter
    key = f"internal:{request.client.host if request.client else 'unknown'}"
    await limiter.check(key)
