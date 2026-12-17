"""Deterministic fakes for the LLM provider boundary.

Only the provider is faked. The router, Chief, context builder, memory policy
and database are the real implementations under test.
"""

import json
from collections.abc import AsyncIterator

from pydantic import BaseModel, ConfigDict, Field

from app.llm import (
    LLMChunk,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    ProviderRouter,
)
from app.tools.base import (
    IdempotencyMode,
    ToolDefinition,
    ToolPermissionTier,
    ToolResult,
    ToolRiskLevel,
)


async def _no_sleep(seconds: float) -> None:
    return None


class FakeLLMProvider(LLMProvider):
    """Scripted provider: each call consumes one item.

    ``script``/``stream_script`` items are either text or an Exception to
    raise. Defaults produce ``"ok"``.
    """

    def __init__(
        self,
        *,
        name: str = "fake",
        model: str = "fake-model-1",
        script: list[str | Exception] | None = None,
        stream_script: list[str | Exception] | None = None,
        usage: LLMUsage | None = None,
    ) -> None:
        self.name = name
        self.model = model
        self.script = list(script or [])
        self.stream_script = list(stream_script or [])
        self.usage = usage or LLMUsage()
        self.requests: list[LLMRequest] = []
        self.generate_calls = 0
        self.stream_calls = 0

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.generate_calls += 1
        self.requests.append(request)
        action = self.script.pop(0) if self.script else "ok"
        if isinstance(action, Exception):
            raise action
        return LLMResponse(text=action, provider=self.name, model=self.model, usage=self.usage)

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        self.stream_calls += 1
        self.requests.append(request)
        script = self.stream_script if self.stream_script else ["ok"]
        for action in script:
            if isinstance(action, Exception):
                raise action
            yield LLMChunk(text=action)
        yield LLMChunk(done=True, usage=self.usage)


def make_router(*providers: FakeLLMProvider, **kwargs) -> ProviderRouter:
    kwargs.setdefault("max_retries", 0)
    kwargs.setdefault("cooldown_seconds", 0.0)
    kwargs.setdefault("sleep", _no_sleep)
    return ProviderRouter(list(providers), **kwargs)


def chief_json(
    *,
    intent: str = "QUESTION",
    needs_tools: bool = False,
    memory_candidate: dict | None = None,
    response: str = "Hello from BLITZ",
) -> str:
    return json.dumps(
        {
            "intent": intent,
            "needs_tools": needs_tools,
            "memory_candidate": memory_candidate,
            "response": response,
        }
    )


# ---------------------------------------------------------------------------
# Tool test helpers
# ---------------------------------------------------------------------------


class EchoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=100)


class EchoOutput(BaseModel):
    echoed: str = Field(min_length=1)


class OtherOutput(BaseModel):
    value: str


async def echo_executor(context, arguments) -> ToolResult:
    args = EchoInput.model_validate(arguments)
    return ToolResult(output=EchoOutput(echoed=args.text), metadata={"length": len(args.text)})


def echo_definition(
    tool_id: str = "test.echo",
    *,
    permission: ToolPermissionTier = ToolPermissionTier.READ_ONLY,
    enabled: bool = True,
    timeout_seconds: float = 5.0,
    rate_limit_per_minute: int | None = None,
    idempotency: IdempotencyMode = IdempotencyMode.SUPPORTED,
    requires_approval: bool = False,
) -> ToolDefinition:
    return ToolDefinition(
        tool_id=tool_id,
        name="Echo",
        description="Echo text back (test tool).",
        version="1.0.0",
        permission=permission,
        risk_level=ToolRiskLevel.LOW,
        idempotency=idempotency,
        timeout_seconds=timeout_seconds,
        input_model=EchoInput,
        output_model=EchoOutput,
        requires_approval=requires_approval,
        enabled=enabled,
        rate_limit_per_minute=rate_limit_per_minute,
    )
