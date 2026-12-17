"""Default tool catalog.

This is the only place built-in tools are registered. An LLM cannot reach it:
registration happens at application startup from static code.
"""

from app.tools.implementations import conversation, memory, system
from app.tools.registry import ToolRegistry


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(system.DEFINITION, system.execute)
    registry.register(memory.DEFINITION, memory.execute)
    registry.register(conversation.DEFINITION, conversation.execute)
    return registry
