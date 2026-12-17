"""Tool domain types: definitions, context, results and permission records.

A ``ToolDefinition`` is pure data/contract - it never contains executable code.
Executors are separate callables registered alongside a definition.
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from app.config import Settings
from app.db import Database

TOOL_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
MAX_TOOL_TIMEOUT_SECONDS = 600.0


class ToolPermissionTier(StrEnum):
    """Permission tiers. Equivalent to the T0-T3 naming in the design docs."""

    READ_ONLY = "read_only"  # T0
    REVERSIBLE = "reversible"  # T1
    SENSITIVE = "sensitive"  # T2 - always requires human approval
    PROHIBITED = "prohibited"  # T3 - can never be registered or executed


class ToolRiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class IdempotencyMode(StrEnum):
    REQUIRED = "required"  # caller must send an idempotency key
    SUPPORTED = "supported"  # key optional; replay returns the stored result
    NONE = "none"  # never retried blindly after ambiguity


class ToolPermissionDecision(StrEnum):
    ALLOWED = "allowed"
    APPROVAL_REQUIRED = "approval_required"
    DENIED = "denied"
    NOT_GRANTED = "not_granted"


class ToolExecutionStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    DENIED = "denied"
    APPROVAL_REQUIRED = "approval_required"
    RATE_LIMITED = "rate_limited"
    AMBIGUOUS = "ambiguous"


class ToolFailureCategory(StrEnum):
    TEMPORARY = "temporary"
    PERMANENT = "permanent"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class ToolDefinition:
    tool_id: str
    name: str
    description: str
    version: str
    permission: ToolPermissionTier
    risk_level: ToolRiskLevel
    idempotency: IdempotencyMode
    timeout_seconds: float
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    requires_approval: bool = False
    enabled: bool = True
    rate_limit_per_minute: int | None = None

    def __post_init__(self) -> None:
        if not TOOL_ID_PATTERN.match(self.tool_id):
            raise ValueError(f"invalid tool id: {self.tool_id!r}")
        if not SEMVER_PATTERN.match(self.version):
            raise ValueError(f"invalid tool version: {self.version!r}")
        if not (0 < self.timeout_seconds <= MAX_TOOL_TIMEOUT_SECONDS):
            raise ValueError("timeout_seconds must be in (0, 600]")
        if not issubclass(self.input_model, BaseModel):
            raise ValueError("input_model must be a Pydantic model")
        if not issubclass(self.output_model, BaseModel):
            raise ValueError("output_model must be a Pydantic model")
        if self.rate_limit_per_minute is not None and self.rate_limit_per_minute < 1:
            raise ValueError("rate_limit_per_minute must be positive")

    @property
    def input_schema(self) -> dict[str, Any]:
        return self.input_model.model_json_schema()

    @property
    def output_schema(self) -> dict[str, Any]:
        return self.output_model.model_json_schema()

    @property
    def effective_requires_approval(self) -> bool:
        return self.requires_approval or self.permission is ToolPermissionTier.SENSITIVE


@dataclass(frozen=True)
class ToolContext:
    """Dependencies handed to an executor. All data access is user-scoped."""

    user_id: UUID
    db: Database
    settings: Settings


@dataclass(frozen=True)
class ToolResult:
    output: BaseModel
    metadata: dict[str, Any] = field(default_factory=dict)


ToolExecutor = Callable[[ToolContext, BaseModel], Awaitable[ToolResult]]


class ToolExecutionFailure(Exception):
    """Raised by an executor with a safe, developer-authored message."""

    def __init__(self, category: ToolFailureCategory, safe_message: str) -> None:
        super().__init__(safe_message)
        self.category = category
        self.safe_message = safe_message


@dataclass(frozen=True)
class ToolPermissionRecord:
    """A user's stored permission row (already mapped by the repository)."""

    tool_id: str
    decision: ToolPermissionDecision
    expires_at: datetime | None
    revoked_at: datetime | None
    updated_at: datetime
