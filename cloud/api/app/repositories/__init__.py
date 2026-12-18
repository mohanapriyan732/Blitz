"""Repositories: SQL access scoped by the verified user id.

Rules enforced in every module:
- ``user_id`` is always a required argument and always appears in the WHERE
  clause (or is set on INSERT). The API passes the verified JWT subject.
- No query relies on RLS: the API connects with a privileged role, so
  ownership is enforced here.
- Rows are mapped explicitly to contracts; raw records never leave.
"""

from app.repositories import (
    approvals,
    automations,
    conversations,
    device_commands,
    devices,
    dispatch_replays,
    memories,
    messages,
    notifications,
    profiles,
    provider_usage,
    scheduled_occurrences,
    tool_audit,
    tool_execution_records,
    tool_permissions,
    workflow_executions,
    workflows,
)

__all__ = [
    "approvals",
    "automations",
    "conversations",
    "device_commands",
    "devices",
    "dispatch_replays",
    "memories",
    "messages",
    "notifications",
    "profiles",
    "provider_usage",
    "scheduled_occurrences",
    "tool_audit",
    "tool_execution_records",
    "tool_permissions",
    "workflow_executions",
    "workflows",
]
