"""Permission evaluation.

Pure decision logic, applied inside the gateway (never only in a planner).
Missing or revoked grants deny.
"""

from dataclasses import dataclass
from datetime import datetime

from app.tools.base import (
    ToolDefinition,
    ToolPermissionDecision,
    ToolPermissionRecord,
    ToolPermissionTier,
)


@dataclass(frozen=True)
class PermissionOutcome:
    decision: ToolPermissionDecision
    approval_required: bool
    reason: str


def evaluate_permission(
    definition: ToolDefinition,
    record: ToolPermissionRecord | None,
    *,
    now: datetime,
) -> PermissionOutcome:
    if definition.permission is ToolPermissionTier.PROHIBITED:
        return PermissionOutcome(ToolPermissionDecision.DENIED, False, "prohibited")
    if record is None:
        return PermissionOutcome(ToolPermissionDecision.NOT_GRANTED, False, "not_granted")
    if record.revoked_at is not None:
        return PermissionOutcome(ToolPermissionDecision.DENIED, False, "revoked")
    if record.expires_at is not None and record.expires_at <= now:
        return PermissionOutcome(ToolPermissionDecision.DENIED, False, "expired")
    if record.decision is ToolPermissionDecision.DENIED:
        return PermissionOutcome(ToolPermissionDecision.DENIED, False, "user_denied")
    if record.decision is ToolPermissionDecision.APPROVAL_REQUIRED:
        return PermissionOutcome(
            ToolPermissionDecision.APPROVAL_REQUIRED, True, "user_requires_approval"
        )
    if definition.effective_requires_approval:
        return PermissionOutcome(
            ToolPermissionDecision.APPROVAL_REQUIRED, True, "tool_requires_approval"
        )
    return PermissionOutcome(ToolPermissionDecision.ALLOWED, False, "granted")
