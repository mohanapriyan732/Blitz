"""BLITZ FastAPI application.

M3 scope: Supabase JWT authentication, PostgreSQL-backed data APIs, and the
first AI conversation engine (Chief agent, Gemini/Groq providers, memory
retrieval, SSE streaming). No Android, scheduler or autonomous execution.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app import APP_VERSION
from app.agents import Chief
from app.agents.orchestrator import AgentOrchestrator
from app.config import Settings, get_settings
from app.db import Database
from app.errors import register_exception_handlers
from app.integrations.crypto import TokenCipher
from app.integrations.oauth import OAuthProvider
from app.integrations.service import IntegrationService
from app.llm import ProviderRouter, build_provider_router
from app.middleware import register_middlewares
from app.planning.service import PlanningService
from app.privacy.account import AccountDeletionGateway
from app.privacy.service import PrivacyService
from app.proactive.service import ProactiveService
from app.projects.service import ProjectService
from app.rate_limit import (
    InMemoryFixedWindowRateLimiter,
    PostgresFixedWindowRateLimiter,
    RateLimiter,
)
from app.routers import (
    agent_runs,
    approvals,
    automations,
    chat,
    conversations,
    device_commands,
    devices,
    identity,
    integrations,
    internal,
    memories,
    messages,
    notifications,
    plans,
    privacy,
    proactive,
    projects,
    system,
    tools,
    workflows,
)
from app.scheduling.ops import OpsService
from app.scheduling.retention import RetentionService
from app.scheduling.service import SchedulerService
from app.services import ChatService, ContextBuilder, MemoryService
from app.services.device_commands import DeviceCommandService
from app.services.notifications import NotificationService
from app.services.push import FcmTransport, PushService, build_fcm_transport
from app.tools.catalog import build_default_registry
from app.tools.gateway import ToolGateway
from app.tools.registry import ToolRegistry
from app.workflows.approvals import ApprovalService
from app.workflows.planner import WorkflowPlanner
from app.workflows.service import WorkflowService
from app.workflows.worker import WorkflowWorker

logger = logging.getLogger("blitz.api")

DEFAULT_RATE_LIMIT = 120
DEFAULT_MAX_BODY_BYTES = 1_048_576


def create_app(
    *,
    settings: Settings | None = None,
    database: Database | None = None,
    rate_limiter: RateLimiter | None = None,
    llm_router: ProviderRouter | None = None,
    tool_registry: ToolRegistry | None = None,
    fcm_transport: FcmTransport | None = None,
    integration_provider: OAuthProvider | None = None,
    integration_cipher: TokenCipher | None = None,
    account_deleter: AccountDeletionGateway | None = None,
) -> FastAPI:
    """Application factory.

    Injected dependencies exist for tests and embedded use; production calls
    ``create_app()`` and resolves everything from the environment.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            resolved = settings or get_settings()
        except RuntimeError as exc:
            # Keep liveness available; data endpoints will fail closed.
            logger.error("configuration incomplete: %s", exc)
            resolved = None

        app.state.settings = resolved
        db = database or Database.from_settings(resolved)
        app.state.database = db
        app.state.rate_limiter = rate_limiter or (
            PostgresFixedWindowRateLimiter(db, resolved.rate_limit_per_minute)
            if resolved is not None and resolved.rate_limit_backend == "postgres"
            else InMemoryFixedWindowRateLimiter(
                resolved.rate_limit_per_minute if resolved else DEFAULT_RATE_LIMIT
            )
        )
        app.state.max_request_body_bytes = (
            resolved.max_request_body_bytes if resolved else DEFAULT_MAX_BODY_BYTES
        )

        http_client: httpx.AsyncClient | None = None
        provider_router = llm_router
        if resolved is not None and provider_router is None:
            http_client = httpx.AsyncClient()
            provider_router = build_provider_router(resolved, http_client)
        app.state.llm_router = provider_router

        memory_service = MemoryService(resolved) if resolved is not None else None
        app.state.memory_service = memory_service
        if resolved is not None and memory_service is not None and provider_router is not None:
            app.state.chat_service = ChatService(
                db=db,
                chief=Chief(
                    provider_router,
                    temperature=resolved.llm_temperature,
                    max_output_tokens=resolved.llm_max_output_tokens,
                    timeout_seconds=resolved.llm_timeout_seconds,
                ),
                memory=memory_service,
                context_builder=ContextBuilder(
                    max_messages=resolved.context_max_messages,
                    token_budget=resolved.context_token_budget,
                    chars_per_token=resolved.context_chars_per_token,
                    memory_max_chars=resolved.memory_context_max_chars,
                ),
                settings=resolved,
            )
        else:
            app.state.chat_service = None

        registry = tool_registry or build_default_registry()
        app.state.tool_registry = registry
        tool_gateway = (
            ToolGateway(registry=registry, db=db, settings=resolved)
            if resolved is not None
            else None
        )
        app.state.tool_gateway = tool_gateway

        planner = (
            WorkflowPlanner(db=db, router=provider_router, registry=registry, settings=resolved)
            if resolved is not None and provider_router is not None
            else None
        )
        app.state.workflow_service = (
            WorkflowService(db=db, planner=planner) if resolved is not None else None
        )
        app.state.planning_service = (
            PlanningService(
                db=db,
                planner=planner,
                workflows=app.state.workflow_service,
            )
            if resolved is not None
            and planner is not None
            and app.state.workflow_service is not None
            else None
        )
        app.state.approval_service = ApprovalService(db) if resolved is not None else None
        push_transport = fcm_transport
        if resolved is not None and push_transport is None:
            push_transport = build_fcm_transport(resolved)
        push_service = (
            PushService(db=db, settings=resolved, transport=push_transport)
            if resolved is not None and push_transport is not None
            else None
        )
        app.state.push_service = push_service
        notification_service = (
            NotificationService(db, push=push_service) if resolved is not None else None
        )
        app.state.notification_service = notification_service
        integration_service = (
            IntegrationService(
                db,
                resolved,
                provider=integration_provider,
                cipher=integration_cipher,
            )
            if resolved is not None
            else None
        )
        app.state.integration_service = integration_service
        app.state.privacy_service = (
            PrivacyService(
                db=db,
                settings=resolved,
                account_deleter=account_deleter,
            )
            if resolved is not None
            else None
        )
        app.state.device_command_service = (
            DeviceCommandService(db=db, settings=resolved) if resolved is not None else None
        )
        app.state.proactive_service = (
            ProactiveService(db=db, settings=resolved, notifier=notification_service)
            if resolved is not None
            else None
        )
        app.state.agent_orchestrator = (
            AgentOrchestrator(
                db=db,
                router=provider_router,
                registry=registry,
                gateway=tool_gateway,
                memory=memory_service,
                settings=resolved,
            )
            if resolved is not None
            and provider_router is not None
            and tool_gateway is not None
            and memory_service is not None
            else None
        )
        app.state.project_service = (
            ProjectService(
                db=db,
                settings=resolved,
                orchestrator=app.state.agent_orchestrator,
            )
            if resolved is not None
            else None
        )
        app.state.scheduler = (
            SchedulerService(db=db, settings=resolved, notifier=notification_service)
            if resolved is not None and notification_service is not None
            else None
        )
        app.state.ops = OpsService(db) if resolved is not None else None
        app.state.retention = (
            RetentionService(db=db, settings=resolved) if resolved is not None else None
        )
        app.state.workflow_worker = (
            WorkflowWorker(
                db=db,
                gateway=tool_gateway,
                registry=registry,
                settings=resolved,
                notifier=notification_service,
            )
            if resolved is not None and tool_gateway is not None
            else None
        )

        await db.start()
        try:
            yield
        finally:
            await db.close()
            if http_client is not None:
                await http_client.aclose()
            if push_transport is not None:
                await push_transport.aclose()
            if integration_service is not None:
                await integration_service.aclose()
            if app.state.privacy_service is not None:
                await app.state.privacy_service.aclose()

    app = FastAPI(
        title="BLITZ API",
        version=APP_VERSION,
        description="Personal autonomous assistant cloud API.",
        lifespan=lifespan,
    )

    if settings is not None:
        # Auth dependencies resolve settings through get_settings(); make the
        # injected configuration authoritative instead of re-reading the env.
        app.dependency_overrides[get_settings] = lambda: settings

    register_exception_handlers(app)
    register_middlewares(app)

    app.include_router(system.router)
    app.include_router(identity.router)
    app.include_router(devices.router)
    app.include_router(conversations.router)
    app.include_router(messages.router)
    app.include_router(chat.router)
    app.include_router(memories.router)
    app.include_router(integrations.router)
    app.include_router(tools.router)
    app.include_router(workflows.router)
    app.include_router(approvals.router)
    app.include_router(internal.router)
    app.include_router(automations.router)
    app.include_router(notifications.router)
    app.include_router(plans.router)
    app.include_router(proactive.router)
    app.include_router(agent_runs.router)
    app.include_router(projects.router)
    app.include_router(privacy.router)
    app.include_router(device_commands.router)
    return app


app = create_app()
