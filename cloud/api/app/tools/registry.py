"""Central tool registry.

Definitions are registered once at startup; nothing at request time (and no
LLM) can add, remove or modify a tool.
"""

from dataclasses import dataclass

from app.tools.base import ToolDefinition, ToolExecutor, ToolPermissionTier


class ToolNotFound(Exception):
    def __init__(self, tool_id: str) -> None:
        super().__init__(f"unknown tool: {tool_id}")
        self.tool_id = tool_id


class ToolAlreadyRegistered(Exception):
    def __init__(self, tool_id: str) -> None:
        super().__init__(f"tool already registered: {tool_id}")
        self.tool_id = tool_id


class ProhibitedToolError(Exception):
    def __init__(self, tool_id: str) -> None:
        super().__init__(f"prohibited tools cannot be registered: {tool_id}")
        self.tool_id = tool_id


@dataclass(frozen=True)
class RegisteredTool:
    definition: ToolDefinition
    executor: ToolExecutor


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, definition: ToolDefinition, executor: ToolExecutor) -> None:
        if definition.permission is ToolPermissionTier.PROHIBITED:
            raise ProhibitedToolError(definition.tool_id)
        if definition.tool_id in self._tools:
            raise ToolAlreadyRegistered(definition.tool_id)
        self._tools[definition.tool_id] = RegisteredTool(definition, executor)

    def resolve(self, tool_id: str) -> RegisteredTool:
        tool = self._tools.get(tool_id)
        if tool is None:
            raise ToolNotFound(tool_id)
        return tool

    def list(self) -> list[RegisteredTool]:
        return [self._tools[key] for key in sorted(self._tools)]

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, tool_id: str) -> bool:
        return tool_id in self._tools
