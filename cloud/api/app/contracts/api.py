"""HTTP request/response contracts.

The canonical JSON Schemas for the contracts shared across languages live in
``shared/contracts/api``. Contract tests assert that these models and the
schemas agree on a fixture corpus.
"""

import uuid
from datetime import datetime, time
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# System and identity
# ---------------------------------------------------------------------------


class HealthResponse(ContractModel):
    """Liveness response of the BLITZ API."""

    status: Literal["ok"]
    service: str
    version: str


class DatabaseHealthResponse(ContractModel):
    """Database diagnostics: never contains the DSN or credentials."""

    status: Literal["ok", "unavailable"]
    database: Literal["up", "down"]
    latency_ms: float | None = None
    pool_size: int | None = None
    pool_idle: int | None = None


class ProfileResponse(ContractModel):
    display_name: str
    timezone: str = Field(min_length=1, max_length=64)
    locale: str = Field(min_length=2, max_length=16)
    preferences: dict[str, Any]
    daily_ai_request_limit: int | None = Field(default=None, gt=0)
    created_at: datetime
    updated_at: datetime


class MeResponse(ContractModel):
    """The authenticated caller: identity from the JWT, profile from the DB."""

    user_id: uuid.UUID
    email: str | None = None
    role: str
    profile: ProfileResponse


# ---------------------------------------------------------------------------
# Devices
# ---------------------------------------------------------------------------


class DeviceCreate(ContractModel):
    device_name: str = Field(min_length=1, max_length=100)
    platform: Literal["android", "web", "ios"] = "android"
    app_version: str | None = Field(default=None, max_length=50)
    android_sdk: int | None = Field(default=None, ge=21, le=100)
    fcm_token: str | None = Field(default=None, min_length=1, max_length=4096)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)


class DeviceResponse(ContractModel):
    """Public device view. FCM tokens are never returned."""

    id: uuid.UUID
    device_name: str
    platform: str
    app_version: str | None = None
    android_sdk: int | None = None
    timezone: str | None = None
    is_active: bool
    last_seen_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class PushTokenUpdate(ContractModel):
    """Token registration for one owned device. Never echoed back."""

    fcm_token: str = Field(min_length=1, max_length=4096)


# ---------------------------------------------------------------------------
# Integrations (M10)
# ---------------------------------------------------------------------------


class IntegrationResponse(ContractModel):
    """Public integration view. OAuth tokens are never returned."""

    id: uuid.UUID
    provider: str
    external_email: str | None = None
    scopes: list[str] = Field(default_factory=list)
    status: str
    connected_at: datetime
    updated_at: datetime


class IntegrationAuthorizeResponse(ContractModel):
    authorization_url: str
    expires_at: datetime


# ---------------------------------------------------------------------------
# Conversations and messages
# ---------------------------------------------------------------------------


class ConversationCreate(ContractModel):
    title: str = Field(default="", max_length=500)


class ConversationResponse(ContractModel):
    id: uuid.UUID
    title: str
    last_message_at: datetime | None = None
    archived_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MessageCreate(ContractModel):
    content: str = Field(min_length=1, max_length=8_000)
    client_message_id: str | None = Field(default=None, min_length=1, max_length=100)


class MessageResponse(ContractModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    client_message_id: str | None = None
    provider: str | None = None
    model: str | None = None
    token_count: int | None = None
    reply_to_message_id: uuid.UUID | None = None
    created_at: datetime


class ChatRequest(ContractModel):
    content: str = Field(min_length=1, max_length=8_000)
    client_message_id: str | None = Field(default=None, min_length=1, max_length=100)


class UsageResponse(ContractModel):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


class ChatResponse(ContractModel):
    user_message: MessageResponse
    assistant_message: MessageResponse
    provider: str
    model: str
    intent: str | None = None
    usage: UsageResponse
    replayed: bool = False


class ChatStreamStart(ContractModel):
    conversation_id: uuid.UUID
    user_message_id: uuid.UUID


class ChatStreamDelta(ContractModel):
    text: str


class ChatStreamDone(ContractModel):
    assistant_message: MessageResponse
    provider: str
    model: str
    usage: UsageResponse


class ChatStreamError(ContractModel):
    code: str
    message: str


# ---------------------------------------------------------------------------
# Memories
# ---------------------------------------------------------------------------


MemoryKind = Literal["preference", "fact", "episodic", "instruction", "goal", "project"]


class MemoryCreate(ContractModel):
    kind: MemoryKind
    content: str = Field(min_length=1, max_length=4_000)
    importance: int = Field(default=3, ge=1, le=5)


class MemoryUpdate(ContractModel):
    """User correction. Editing always marks the memory user_corrected."""

    kind: MemoryKind | None = None
    content: str | None = Field(default=None, min_length=1, max_length=4_000)
    importance: int | None = Field(default=None, ge=1, le=5)
    expires_at: datetime | None = None
    review_at: datetime | None = None


class MemoryResponse(ContractModel):
    id: uuid.UUID
    kind: str
    content: str
    importance: int = Field(ge=1, le=5)
    confidence: float | None = Field(default=None, ge=0, le=1)
    source: str
    origin: str = "explicit"
    metadata: dict[str, Any]
    last_accessed_at: datetime | None = None
    archived_at: datetime | None = None
    expires_at: datetime | None = None
    review_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MemoryPreferencesResponse(ContractModel):
    auto_extraction: bool
    updated_at: datetime


class MemoryPreferencesUpdate(ContractModel):
    auto_extraction: bool


class MemoryClearResponse(ContractModel):
    deleted: int


# ---------------------------------------------------------------------------
# Pagination and errors
# ---------------------------------------------------------------------------


class PaginationParams(ContractModel):
    limit: int
    offset: int


class Page[T](ContractModel):
    items: list[T]
    limit: int
    offset: int
    has_more: bool


class ErrorDetail(ContractModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    details: list[dict[str, Any]] | None = None


class ErrorResponse(ContractModel):
    error: ErrorDetail


# ---------------------------------------------------------------------------
# Tools (M4A)
# ---------------------------------------------------------------------------


class ToolInfo(ContractModel):
    """Public catalog entry. No executor or internal detail is exposed."""

    tool_id: str
    name: str
    description: str
    version: str
    permission: str
    risk_level: str
    requires_approval: bool
    enabled: bool
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    permission_decision: str
    available: bool


class ToolExecuteRequest(ContractModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolExecutionResponse(ContractModel):
    execution_id: uuid.UUID
    tool_id: str
    status: str
    output: dict[str, Any]
    duration_ms: int | None = None
    replayed: bool = False


class ToolExecutionSummary(ContractModel):
    execution_id: uuid.UUID
    tool_id: str
    tool_version: str
    status: str
    error_category: str | None = None
    permission_decision: str
    approval_required: bool
    argument_hash: str
    duration_ms: int | None = None
    started_at: datetime
    finished_at: datetime | None = None


class ToolPermissionUpdate(ContractModel):
    decision: Literal["allowed", "denied"]


class ToolPermissionResponse(ContractModel):
    tool_id: str
    decision: str
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    updated_at: datetime


# ---------------------------------------------------------------------------
# Workflows and approvals (M4B)
# ---------------------------------------------------------------------------


class WorkflowPlanRequest(ContractModel):
    instruction: str = Field(min_length=3, max_length=2_000)


class WorkflowPlanStep(ContractModel):
    sequence: int = Field(ge=1, le=8)
    tool_id: str
    tool_version: str
    arguments: dict[str, Any]
    argument_hash: str
    depends_on: list[int] = Field(default_factory=list)
    requires_approval: bool = False
    reason: str = ""


class WorkflowPlanResponse(ContractModel):
    feasible: bool
    goal: str
    explanation: str = ""
    steps: list[WorkflowPlanStep] = Field(default_factory=list)
    # M11 planning metadata (backward compatible defaults).
    intent: str = ""
    constraints: list[str] = Field(default_factory=list)
    risk_level: str = "low"
    approval_steps: list[int] = Field(default_factory=list)
    needs_clarification: bool = False
    questions: list[str] = Field(default_factory=list)


class WorkflowCreate(ContractModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2_000)
    plan: WorkflowPlanResponse


class WorkflowStepResponse(ContractModel):
    id: uuid.UUID
    sequence_number: int
    tool_id: str
    tool_version: str
    status: str
    requires_approval: bool
    attempt_count: int
    max_attempts: int
    next_retry_at: datetime | None = None
    last_error_category: str | None = None
    argument_hash: str
    depends_on: list[int]


class WorkflowResponse(ContractModel):
    id: uuid.UUID
    title: str
    description: str
    status: str
    goal: str
    step_count: int
    created_at: datetime
    updated_at: datetime


class WorkflowDetailResponse(WorkflowResponse):
    steps: list[WorkflowStepResponse]


class WorkflowExecutionResponse(ContractModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    status: str
    current_step_sequence: int | None = None
    retry_count: int
    failure: dict[str, Any] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class PlanDraftResponse(ContractModel):
    """Persisted preview: ready, awaiting clarification, executed or discarded."""

    id: uuid.UUID
    status: str
    request: str
    plan: WorkflowPlanResponse
    questions: list[str] = Field(default_factory=list)
    answers: list[str] = Field(default_factory=list)
    workflow_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class PlanClarifyRequest(ContractModel):
    """One answer per stored question, in order."""

    answers: list[str] = Field(min_length=1, max_length=5)


class PlanExecutionResponse(ContractModel):
    workflow_id: uuid.UUID
    execution: WorkflowExecutionResponse


class ApprovalResponse(ContractModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    workflow_execution_id: uuid.UUID
    workflow_step_id: uuid.UUID
    tool_id: str
    tool_version: str
    argument_hash: str
    action_summary: str
    status: str
    expires_at: datetime
    decided_by: uuid.UUID | None = None
    decided_at: datetime | None = None
    consumed_at: datetime | None = None
    created_at: datetime


class WorkerTickResponse(ContractModel):
    claimed: bool
    recovered: int = 0
    workflow_execution_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None
    action: str = "idle"
    tool_status: str | None = None


# ---------------------------------------------------------------------------
# Scheduling, notifications, device commands (M4C)
# ---------------------------------------------------------------------------


class AutomationCreate(ContractModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    workflow_id: uuid.UUID
    schedule: dict[str, Any]
    timezone: str = Field(min_length=1, max_length=64)
    misfire_policy: Literal["skip", "coalesce", "catch_up"] = "skip"
    max_catch_up: int = Field(default=3, ge=0, le=10)
    ends_at: datetime | None = None


class AutomationUpdate(ContractModel):
    schedule: dict[str, Any]
    timezone: str = Field(min_length=1, max_length=64)
    misfire_policy: Literal["skip", "coalesce", "catch_up"]
    max_catch_up: int = Field(ge=0, le=10)


class AutomationResponse(ContractModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    title: str
    description: str
    kind: str
    schedule: dict[str, Any]
    timezone: str
    status: str
    misfire_policy: str
    max_catch_up: int
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    ends_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ScheduledOccurrenceResponse(ContractModel):
    id: uuid.UUID
    automation_id: uuid.UUID
    occurrence_at: datetime
    status: str
    workflow_execution_id: uuid.UUID | None = None
    created_at: datetime


class NotificationResponse(ContractModel):
    id: uuid.UUID
    type: str
    title: str
    body: str
    workflow_id: uuid.UUID | None = None
    workflow_execution_id: uuid.UUID | None = None
    automation_id: uuid.UUID | None = None
    approval_id: uuid.UUID | None = None
    read_at: datetime | None = None
    created_at: datetime


class NotificationPreferencesResponse(ContractModel):
    push_enabled: bool
    workflow_completed: bool
    workflow_failed: bool
    approval_required: bool
    automation: bool
    system_alert: bool
    proactive: bool = True
    updated_at: datetime


class NotificationPreferencesUpdate(ContractModel):
    push_enabled: bool | None = None
    workflow_completed: bool | None = None
    workflow_failed: bool | None = None
    approval_required: bool | None = None
    automation: bool | None = None
    system_alert: bool | None = None
    proactive: bool | None = None


class PushTickResponse(ContractModel):
    """Delivery worker result. `sent` is FCM acceptance, not user visibility."""

    claimed: int = 0
    sent: int = 0
    retrying: int = 0
    failed: int = 0
    skipped: int = 0


# ---------------------------------------------------------------------------
# Proactive intelligence (M12)
# ---------------------------------------------------------------------------


class ProactivePreferencesResponse(ContractModel):
    enabled: bool
    calendar_suggestions: bool
    approval_suggestions: bool
    workflow_suggestions: bool
    goal_suggestions: bool
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    max_per_day: int
    updated_at: datetime


class ProactivePreferencesUpdate(ContractModel):
    enabled: bool | None = None
    calendar_suggestions: bool | None = None
    approval_suggestions: bool | None = None
    workflow_suggestions: bool | None = None
    goal_suggestions: bool | None = None
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    max_per_day: int | None = Field(default=None, ge=1, le=20)


class ProactiveSuggestionResponse(ContractModel):
    id: uuid.UUID
    category: str
    title: str
    body: str
    reason: str
    status: str
    workflow_id: uuid.UUID | None = None
    approval_id: uuid.UUID | None = None
    memory_id: uuid.UUID | None = None
    expires_at: datetime | None = None
    notified_at: datetime | None = None
    created_at: datetime


class ProactiveTickResponse(ContractModel):
    users: int = 0
    suggestions: int = 0
    notified: int = 0


# ---------------------------------------------------------------------------
# Multi-agent orchestration (M13)
# ---------------------------------------------------------------------------


class AgentRunCreate(ContractModel):
    request: str = Field(min_length=3, max_length=4_000)


class AgentRunResume(ContractModel):
    answer: str = Field(min_length=1, max_length=1_000)


class AgentStepResponse(ContractModel):
    sequence: int
    role: str
    status: str
    summary: str = ""
    output_tokens: int = 0
    latency_ms: int | None = None
    error: str | None = None
    created_at: datetime


class AgentRunResponse(ContractModel):
    id: uuid.UUID
    status: str
    request: str
    result: dict[str, Any] | None = None
    error: str | None = None
    calls_used: int = 0
    max_calls: int = 4
    output_tokens_used: int = 0
    steps: list[AgentStepResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class AgentTickResponse(ContractModel):
    claimed: int = 0
    advanced: int = 0
    completed: int = 0
    failed: int = 0


# ---------------------------------------------------------------------------
# Long-running projects (M14)
# ---------------------------------------------------------------------------


class ProjectCreate(ContractModel):
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(min_length=3, max_length=2_000)
    constraints: list[str] = Field(default_factory=list, max_length=20)
    completion_criteria: str = Field(default="", max_length=2_000)


class ProjectUpdate(ContractModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    goal: str | None = Field(default=None, min_length=3, max_length=2_000)
    constraints: list[str] | None = Field(default=None, max_length=20)
    completion_criteria: str | None = Field(default=None, max_length=2_000)


class ProjectMilestoneCreate(ContractModel):
    title: str = Field(min_length=1, max_length=200)
    completion_criteria: str = Field(default="", max_length=2_000)


class ProjectTaskCreate(ContractModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4_000)
    kind: Literal["manual", "agent"] = "manual"
    milestone_id: uuid.UUID | None = None
    depends_on: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    requires_approval: bool = False
    max_attempts: int = Field(default=3, ge=1, le=5)


class ProjectTaskNote(ContractModel):
    note: str = Field(default="", max_length=1_000)


class ProjectVerifyRequest(ContractModel):
    note: str = Field(min_length=1, max_length=1_000)


class ProjectNoteCreate(ContractModel):
    detail: str = Field(min_length=1, max_length=2_000)


class ProjectTaskResponse(ContractModel):
    id: uuid.UUID
    milestone_id: uuid.UUID | None = None
    title: str
    description: str
    kind: str
    status: str
    depends_on: list[uuid.UUID] = Field(default_factory=list)
    agent_run_id: uuid.UUID | None = None
    workflow_id: uuid.UUID | None = None
    requires_approval: bool
    approved_at: datetime | None = None
    attempt_count: int
    max_attempts: int
    last_error: str | None = None
    completion_note: str | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ProjectMilestoneResponse(ContractModel):
    id: uuid.UUID
    title: str
    sequence: int
    status: str
    completion_criteria: str
    completed_at: datetime | None = None
    created_at: datetime


class ProjectEventResponse(ContractModel):
    id: uuid.UUID
    kind: str
    actor: str
    task_id: uuid.UUID | None = None
    detail: str
    created_at: datetime


class ProjectSummary(ContractModel):
    total_tasks: int = 0
    completed_tasks: int = 0
    running_tasks: int = 0
    blocked_tasks: int = 0
    failed_tasks: int = 0
    waiting_tasks: int = 0
    pending_tasks: int = 0
    progress_percent: int = 0
    next_task: str | None = None


class ProjectResponse(ContractModel):
    id: uuid.UUID
    title: str
    goal: str
    constraints: list[str] = Field(default_factory=list)
    status: str
    completion_criteria: str
    verification_note: str | None = None
    verified_at: datetime | None = None
    summary: ProjectSummary = Field(default_factory=ProjectSummary)
    milestones: list[ProjectMilestoneResponse] = Field(default_factory=list)
    tasks: list[ProjectTaskResponse] = Field(default_factory=list)
    events: list[ProjectEventResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class ProjectTickResponse(ContractModel):
    claimed: int = 0
    transitions: int = 0


class AccountDeleteRequest(ContractModel):
    """Destructive self-service deletion requires an explicit literal."""

    confirm: Literal["DELETE"]


class DeviceCommandCreate(ContractModel):
    device_id: uuid.UUID
    tool_id: str = Field(min_length=1, max_length=100)
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1, max_length=200)
    ttl_seconds: int = Field(default=600, ge=30, le=86_400)


class DeviceCommandResponse(ContractModel):
    id: uuid.UUID
    device_id: uuid.UUID
    tool_id: str
    tool_version: str
    payload: dict[str, Any]
    status: str
    idempotency_key: str
    expires_at: datetime
    delivered_at: datetime | None = None
    acked_at: datetime | None = None
    result: dict[str, Any] | None = None
    error_category: str | None = None
    created_at: datetime
    updated_at: datetime


class DeviceAckRequest(ContractModel):
    result: dict[str, Any] | None = None
    error_category: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.result is None) == (self.error_category is None):
            raise ValueError("provide exactly one of result or error_category")
        return self


class DispatchResponse(ContractModel):
    claimed: int
    dispatched: int
    skipped: int
    failed: int
    workflow_execution_ids: list[uuid.UUID] = Field(default_factory=list)


class OpsMetricsResponse(ContractModel):
    due_schedules: int
    pending_occurrences: int
    pending_workflows: int
    expired_leases: int
    retry_backlog: int
    failed_workflows: int
    pending_notifications: int
    pending_device_commands: int
    queued_push_deliveries: int = 0
    failed_push_deliveries: int = 0
    agent_runs_active: int = 0
    projects_active: int = 0
    pending_approvals: int = 0
    proactive_pending: int = 0
    provider_failures_24h: int = 0
