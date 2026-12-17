"""Provider-independent LLM interface.

Agents depend only on these types and on ``LLMProvider``. No agent imports a
vendor SDK or an adapter.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class LLMUsage:
    """Token usage exactly as reported by the provider (never estimated)."""

    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class LLMRequest:
    messages: list[ChatMessage]
    system: str | None = None
    temperature: float = 0.4
    max_output_tokens: int = 1024
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str = ""
    model: str = ""
    usage: LLMUsage = field(default_factory=LLMUsage)
    latency_ms: int = 0


@dataclass(frozen=True)
class LLMChunk:
    """One streamed piece. ``done`` marks the final chunk (with usage)."""

    text: str = ""
    usage: LLMUsage | None = None
    provider: str = ""
    model: str = ""
    done: bool = False


class LLMProvider(Protocol):
    name: str
    model: str

    async def generate(self, request: LLMRequest) -> LLMResponse: ...

    def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]: ...
