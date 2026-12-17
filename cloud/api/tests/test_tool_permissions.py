"""Permission evaluation matrix and repository scoping."""

from datetime import UTC, datetime, timedelta

from app.repositories import tool_permissions
from app.tools.base import (
    ToolPermissionDecision,
    ToolPermissionRecord,
    ToolPermissionTier,
)
from app.tools.permissions import evaluate_permission
from tests.fakes import echo_definition

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def record(
    decision: ToolPermissionDecision = ToolPermissionDecision.ALLOWED,
    *,
    expires_at=None,
    revoked_at=None,
) -> ToolPermissionRecord:
    return ToolPermissionRecord(
        tool_id="test.echo",
        decision=decision,
        expires_at=expires_at,
        revoked_at=revoked_at,
        updated_at=NOW,
    )


def test_missing_grant_is_not_granted():
    outcome = evaluate_permission(echo_definition(), None, now=NOW)
    assert outcome.decision is ToolPermissionDecision.NOT_GRANTED
    assert outcome.approval_required is False


def test_allowed_grant():
    outcome = evaluate_permission(echo_definition(), record(), now=NOW)
    assert outcome.decision is ToolPermissionDecision.ALLOWED


def test_user_denial_blocks():
    outcome = evaluate_permission(echo_definition(), record(ToolPermissionDecision.DENIED), now=NOW)
    assert outcome.decision is ToolPermissionDecision.DENIED


def test_revoked_grant_blocks_even_if_decision_was_allowed():
    outcome = evaluate_permission(
        echo_definition(), record(revoked_at=NOW - timedelta(minutes=1)), now=NOW
    )
    assert outcome.decision is ToolPermissionDecision.DENIED


def test_expired_grant_blocks():
    outcome = evaluate_permission(
        echo_definition(), record(expires_at=NOW - timedelta(seconds=1)), now=NOW
    )
    assert outcome.decision is ToolPermissionDecision.DENIED


def test_approval_required_grant():
    outcome = evaluate_permission(
        echo_definition(), record(ToolPermissionDecision.APPROVAL_REQUIRED), now=NOW
    )
    assert outcome.decision is ToolPermissionDecision.APPROVAL_REQUIRED
    assert outcome.approval_required is True


def test_sensitive_tool_always_requires_approval():
    definition = echo_definition(tool_id="test.sensitive", permission=ToolPermissionTier.SENSITIVE)
    outcome = evaluate_permission(definition, record(), now=NOW)
    assert outcome.decision is ToolPermissionDecision.APPROVAL_REQUIRED


def test_requires_approval_flag():
    definition = echo_definition(requires_approval=True)
    outcome = evaluate_permission(definition, record(), now=NOW)
    assert outcome.decision is ToolPermissionDecision.APPROVAL_REQUIRED


def test_prohibited_tool_is_denied():
    definition = echo_definition(permission=ToolPermissionTier.PROHIBITED)
    outcome = evaluate_permission(definition, record(), now=NOW)
    assert outcome.decision is ToolPermissionDecision.DENIED


async def test_permission_repository_is_user_scoped(db, users):
    async with db.connection() as conn:
        await tool_permissions.upsert(
            conn, users["alice"], "test.echo", ToolPermissionDecision.ALLOWED
        )
        assert await tool_permissions.get(conn, users["alice"], "test.echo") is not None
        assert await tool_permissions.get(conn, users["bob"], "test.echo") is None

        assert await tool_permissions.revoke(conn, users["bob"], "test.echo") is False
        assert await tool_permissions.revoke(conn, users["alice"], "test.echo") is True

        revoked = await tool_permissions.get(conn, users["alice"], "test.echo")
        assert revoked.revoked_at is not None

        regranted = await tool_permissions.upsert(
            conn, users["alice"], "test.echo", ToolPermissionDecision.DENIED
        )
        assert regranted.revoked_at is None
        assert regranted.decision is ToolPermissionDecision.DENIED

        bob_records = await tool_permissions.list_for_user(conn, users["bob"])
        assert bob_records == []
