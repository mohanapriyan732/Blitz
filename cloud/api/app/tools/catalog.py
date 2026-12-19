"""Default tool catalog.

This is the only place built-in tools are registered. An LLM cannot reach it:
registration happens at application startup from static code.
"""

from app.tools.implementations import conversation, integrations, memory, system
from app.tools.registry import ToolRegistry


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(system.DEFINITION, system.execute)
    registry.register(memory.DEFINITION, memory.execute)
    registry.register(conversation.DEFINITION, conversation.execute)
    for definition, executor in (
        (integrations.CALENDAR_EVENTS, integrations.execute_calendar_events),
        (integrations.CALENDAR_AVAILABILITY, integrations.execute_calendar_availability),
        (integrations.CALENDAR_CREATE, integrations.execute_calendar_create),
        (integrations.CALENDAR_UPDATE, integrations.execute_calendar_update),
        (integrations.CALENDAR_CANCEL, integrations.execute_calendar_cancel),
        (integrations.EMAIL_SEARCH, integrations.execute_email_search),
        (integrations.EMAIL_READ, integrations.execute_email_read),
        (integrations.EMAIL_DRAFT, integrations.execute_email_draft),
        (integrations.EMAIL_SEND, integrations.execute_email_send),
    ):
        registry.register(definition, executor)
    return registry
