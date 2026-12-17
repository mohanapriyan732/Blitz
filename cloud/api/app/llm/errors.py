"""Provider error taxonomy.

Raw provider messages and bodies are deliberately not stored: they may echo
request content. Only the provider name, a classification and the HTTP status
are kept.
"""

from dataclasses import dataclass
from enum import StrEnum

import httpx

from app.llm.base import LLMUsage


class ProviderErrorKind(StrEnum):
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    AUTH = "auth"
    INVALID_REQUEST = "invalid_request"
    INVALID_RESPONSE = "invalid_response"


class ProviderError(Exception):
    def __init__(
        self, provider: str, kind: ProviderErrorKind, *, status_code: int | None = None
    ) -> None:
        super().__init__(f"{provider}:{kind.value}")
        self.provider = provider
        self.kind = kind
        self.status_code = status_code

    @property
    def retryable(self) -> bool:
        return self.kind in {
            ProviderErrorKind.RATE_LIMITED,
            ProviderErrorKind.TIMEOUT,
            ProviderErrorKind.UNAVAILABLE,
        }

    @property
    def usage_status(self) -> str:
        return {
            ProviderErrorKind.RATE_LIMITED: "rate_limited",
            ProviderErrorKind.TIMEOUT: "timeout",
            ProviderErrorKind.INVALID_RESPONSE: "invalid_response",
        }.get(self.kind, "failed")


@dataclass(frozen=True)
class ProviderAttempt:
    """One provider call, for the usage ledger."""

    provider: str
    model: str
    status: str  # succeeded | failed | rate_limited | timeout | invalid_response
    latency_ms: int
    error_code: str | None = None
    usage: LLMUsage | None = None


class AllProvidersFailed(Exception):
    def __init__(self, attempts: list[ProviderAttempt]) -> None:
        super().__init__("all LLM providers failed")
        self.attempts = attempts

    @property
    def kinds(self) -> set[ProviderErrorKind]:
        return {
            ProviderErrorKind(attempt.error_code)
            for attempt in self.attempts
            if attempt.error_code in set(ProviderErrorKind)
        }


def error_for_status(provider: str, status_code: int) -> ProviderError:
    if status_code == 429:
        kind = ProviderErrorKind.RATE_LIMITED
    elif status_code in (401, 403):
        kind = ProviderErrorKind.AUTH
    elif status_code == 408:
        kind = ProviderErrorKind.TIMEOUT
    elif status_code >= 500:
        kind = ProviderErrorKind.UNAVAILABLE
    elif status_code == 400:
        kind = ProviderErrorKind.INVALID_REQUEST
    else:
        kind = ProviderErrorKind.UNAVAILABLE
    return ProviderError(provider, kind, status_code=status_code)


def map_httpx_error(provider: str, exc: httpx.HTTPError) -> ProviderError:
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError(provider, ProviderErrorKind.TIMEOUT)
    return ProviderError(provider, ProviderErrorKind.UNAVAILABLE)
