"""Repositories: SQL access scoped by the authenticated user.

Rules enforced in every module:
- ``user_id`` is always a required argument and always appears in the WHERE
  clause (or is set on INSERT). The API passes the verified JWT subject.
- No query relies on RLS: the API connects with a privileged role, so
  ownership is enforced here.
- Rows are mapped explicitly to contracts; raw records never leave.
"""

from app.repositories import (
    conversations,
    devices,
    memories,
    messages,
    profiles,
    provider_usage,
    tool_audit,
    tool_execution_records,
    tool_permissions,
)

__all__ = [
    "conversations",
    "devices",
    "memories",
    "messages",
    "profiles",
    "provider_usage",
    "tool_audit",
    "tool_execution_records",
    "tool_permissions",
]
