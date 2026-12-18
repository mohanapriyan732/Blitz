"""Workflow error categories, retry policy and backoff."""

import random
from collections.abc import Callable
from enum import StrEnum

from app.tools.errors import ToolErrorCode, ToolExecutionError


class WorkflowErrorCategory(StrEnum):
    TRANSIENT = "transient_failure"
    PERMANENT = "permanent_failure"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    AUTHENTICATION = "authentication_failure"
    PERMISSION_DENIED = "permission_denied"
    APPROVAL_REQUIRED = "approval_required"
    AMBIGUOUS = "ambiguous_outcome"
    RESOURCE_UNAVAILABLE = "resource_unavailable"


RETRYABLE = {
    WorkflowErrorCategory.TRANSIENT,
    WorkflowErrorCategory.RATE_LIMIT,
    WorkflowErrorCategory.TIMEOUT,
    WorkflowErrorCategory.RESOURCE_UNAVAILABLE,
}

# Outcomes where the side effect may have happened: never retried blindly.
AMBIGUOUS_CATEGORIES = {
    WorkflowErrorCategory.AMBIGUOUS,
    WorkflowErrorCategory.TIMEOUT,
}

_MAP: dict[ToolErrorCode, WorkflowErrorCategory] = {
    ToolErrorCode.TIMEOUT: WorkflowErrorCategory.TIMEOUT,
    ToolErrorCode.RATE_LIMITED: WorkflowErrorCategory.RATE_LIMIT,
    ToolErrorCode.TEMPORARY_FAILURE: WorkflowErrorCategory.TRANSIENT,
    ToolErrorCode.PERMISSION_DENIED: WorkflowErrorCategory.PERMISSION_DENIED,
    ToolErrorCode.APPROVAL_REQUIRED: WorkflowErrorCategory.APPROVAL_REQUIRED,
    ToolErrorCode.AMBIGUOUS_OUTCOME: WorkflowErrorCategory.AMBIGUOUS,
    ToolErrorCode.IDEMPOTENCY_CONFLICT: WorkflowErrorCategory.AMBIGUOUS,
    ToolErrorCode.UNKNOWN_TOOL: WorkflowErrorCategory.RESOURCE_UNAVAILABLE,
    ToolErrorCode.TOOL_DISABLED: WorkflowErrorCategory.PERMANENT,
    ToolErrorCode.INVALID_ARGUMENTS: WorkflowErrorCategory.PERMANENT,
    ToolErrorCode.PERMANENT_FAILURE: WorkflowErrorCategory.PERMANENT,
    ToolErrorCode.IDEMPOTENCY_KEY_REQUIRED: WorkflowErrorCategory.PERMANENT,
}


def classify_tool_error(exc: ToolExecutionError) -> WorkflowErrorCategory:
    return _MAP.get(exc.code, WorkflowErrorCategory.PERMANENT)


def backoff_delay(
    attempt: int,
    *,
    base_seconds: float = 2.0,
    cap_seconds: float = 300.0,
    jitter: float = 0.2,
    random_fn: Callable[[], float] = random.random,
) -> float:
    """Exponential backoff with bounded jitter."""
    raw = min(cap_seconds, base_seconds * (2 ** max(0, attempt - 1)))
    factor = 1 + jitter * (2 * random_fn() - 1)
    return max(0.0, raw * factor)
