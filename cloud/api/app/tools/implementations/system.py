"""Read-only demonstration tool: current server time."""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict

from app.tools.base import (
    IdempotencyMode,
    ToolContext,
    ToolDefinition,
    ToolPermissionTier,
    ToolResult,
    ToolRiskLevel,
)


class GetCurrentTimeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetCurrentTimeOutput(BaseModel):
    utc_time: datetime
    epoch_seconds: int


DEFINITION = ToolDefinition(
    tool_id="system.get_current_time",
    name="Get current time",
    description="Read the current server time in UTC.",
    version="1.0.0",
    permission=ToolPermissionTier.READ_ONLY,
    risk_level=ToolRiskLevel.LOW,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=5.0,
    input_model=GetCurrentTimeInput,
    output_model=GetCurrentTimeOutput,
    rate_limit_per_minute=60,
)


async def execute(context: ToolContext, arguments: BaseModel) -> ToolResult:
    GetCurrentTimeInput.model_validate(arguments)
    now = datetime.now(UTC)
    return ToolResult(
        output=GetCurrentTimeOutput(utc_time=now, epoch_seconds=int(now.timestamp())),
        metadata={"clock": "system"},
    )
