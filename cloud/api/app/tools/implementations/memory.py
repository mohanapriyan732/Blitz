"""Read-only demonstration tool: search the caller's memories."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.services.memory import MemoryService
from app.tools.base import (
    IdempotencyMode,
    ToolContext,
    ToolDefinition,
    ToolPermissionTier,
    ToolResult,
    ToolRiskLevel,
)


class MemorySearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=512)
    limit: int = Field(default=5, ge=1, le=20)


class MemorySearchItem(BaseModel):
    id: UUID
    kind: str
    content: str
    importance: int
    created_at: datetime


class MemorySearchOutput(BaseModel):
    items: list[MemorySearchItem]
    count: int


DEFINITION = ToolDefinition(
    tool_id="memory.search",
    name="Search memories",
    description="Search the authenticated user's long-term memories by keyword.",
    version="1.0.0",
    permission=ToolPermissionTier.READ_ONLY,
    risk_level=ToolRiskLevel.LOW,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=10.0,
    input_model=MemorySearchInput,
    output_model=MemorySearchOutput,
    rate_limit_per_minute=30,
)


async def execute(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = MemorySearchInput.model_validate(arguments)
    service = MemoryService(context.settings)
    async with context.db.connection() as conn:
        found = await service.retrieve(conn, context.user_id, args.query, limit=args.limit)
    items = [
        MemorySearchItem(
            id=memory.id,
            kind=memory.kind,
            content=memory.content,
            importance=memory.importance,
            created_at=memory.created_at,
        )
        for memory in found
    ]
    return ToolResult(
        output=MemorySearchOutput(items=items, count=len(items)),
        metadata={"result_count": len(items)},
    )
