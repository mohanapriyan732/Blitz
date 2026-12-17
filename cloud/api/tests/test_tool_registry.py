"""Tool registry: static registration, duplicates, prohibited tools, schemas."""

import pytest

from app.tools.base import ToolPermissionTier
from app.tools.registry import (
    ProhibitedToolError,
    ToolAlreadyRegistered,
    ToolNotFound,
    ToolRegistry,
)
from tests.fakes import echo_definition, echo_executor


def test_register_and_resolve():
    registry = ToolRegistry()
    definition = echo_definition()
    registry.register(definition, echo_executor)

    assert len(registry) == 1
    assert "test.echo" in registry
    resolved = registry.resolve("test.echo")
    assert resolved.definition is definition
    assert resolved.executor is echo_executor
    assert [tool.definition.tool_id for tool in registry.list()] == ["test.echo"]


def test_duplicate_registration_rejected():
    registry = ToolRegistry()
    registry.register(echo_definition(), echo_executor)
    with pytest.raises(ToolAlreadyRegistered):
        registry.register(echo_definition(), echo_executor)
    assert len(registry) == 1


def test_prohibited_tool_can_never_be_registered():
    registry = ToolRegistry()
    with pytest.raises(ProhibitedToolError):
        registry.register(echo_definition(permission=ToolPermissionTier.PROHIBITED), echo_executor)
    assert len(registry) == 0


def test_unknown_tool_rejected():
    with pytest.raises(ToolNotFound):
        ToolRegistry().resolve("does.not_exist")


@pytest.mark.parametrize(
    "tool_id", ["Echo", "echo", "echo.", ".echo", "echo..run", "echo.run!", "a.b c"]
)
def test_invalid_tool_ids_rejected(tool_id):
    with pytest.raises(ValueError):
        echo_definition(tool_id)


def test_definition_exposes_closed_schemas():
    definition = echo_definition()
    input_schema = definition.input_schema
    assert input_schema["additionalProperties"] is False
    assert set(input_schema["required"]) == {"text"}
    assert definition.effective_requires_approval is False

    sensitive = echo_definition(tool_id="test.sensitive", permission=ToolPermissionTier.SENSITIVE)
    assert sensitive.effective_requires_approval is True


def test_disabled_tool_stays_registered_but_marked():
    registry = ToolRegistry()
    registry.register(echo_definition(enabled=False), echo_executor)
    assert registry.resolve("test.echo").definition.enabled is False
