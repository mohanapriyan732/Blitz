"""Read-only demonstration tool: summarize one of the caller's conversations."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.repositories import conversations, messages
from app.tools.base import (
    IdempotencyMode,
    ToolContext,
    ToolDefinition,
    ToolPermissionTier,
    ToolResult,
    ToolRiskLevel,
)


class ConversationSummaryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID


class ConversationSummaryOutput(BaseModel):
    found: bool
    conversation_id: UUID
    title: str | None = None
    message_count: int = 0
    last_message_at: datetime | None = None


DEFINITION = ToolDefinition(
    tool_id="conversation.get_summary",
    name="Get conversation summary",
    description="Summarize one of the authenticated user's conversations.",
    version="1.0.0",
    permission=ToolPermissionTier.READ_ONLY,
    risk_level=ToolRiskLevel.LOW,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=10.0,
    input_model=ConversationSummaryInput,
    output_model=ConversationSummaryOutput,
    rate_limit_per_minute=30,
)


async def execute(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = ConversationSummaryInput.model_validate(arguments)
    async with context.db.connection() as conn:
        conversation = await conversations.get(conn, context.user_id, args.conversation_id)
        if conversation is None:
            # Same answer for missing and another user's conversation.
            return ToolResult(
                output=ConversationSummaryOutput(found=False, conversation_id=args.conversation_id),
                metadata={"found": False},
            )
        count = await messages.count_for_conversation(conn, context.user_id, args.conversation_id)
    return ToolResult(
        output=ConversationSummaryOutput(
            found=True,
            conversation_id=conversation.id,
            title=conversation.title,
            message_count=count,
            last_message_at=conversation.last_message_at,
        ),
        metadata={"found": True, "message_count": count},
    )
