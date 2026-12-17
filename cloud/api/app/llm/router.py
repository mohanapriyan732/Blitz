"""Provider selection, bounded retries and bounded fallback.

Policy:
- providers are tried in configured order;
- a retryable error (timeout / 5xx) gets at most ``max_retries`` retries on the
  same provider with linear backoff;
- a rate limit never retries in-request: the provider is put in cooldown and
  the next provider is tried;
- fallback only happens *before* any streamed text, so clients never receive
  duplicated partial output;
- total work is bounded by ``providers × (1 + max_retries)``.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace

import httpx

from app.config import Settings
from app.llm.base import LLMChunk, LLMProvider, LLMRequest, LLMResponse
from app.llm.errors import (
    AllProvidersFailed,
    ProviderAttempt,
    ProviderError,
    ProviderErrorKind,
)
from app.llm.gemini import GeminiProvider
from app.llm.groq import GroqProvider

logger = logging.getLogger("blitz.llm.router")


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class ProviderRouter:
    def __init__(
        self,
        providers: list[LLMProvider],
        *,
        max_retries: int = 1,
        retry_backoff_seconds: float = 0.25,
        cooldown_seconds: float = 60.0,
        sleep: Callable = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._providers = list(providers)
        self._max_retries = max(0, max_retries)
        self._retry_backoff_seconds = retry_backoff_seconds
        self._cooldown_seconds = cooldown_seconds
        self._cooldown_until: dict[str, float] = {}
        self._sleep = sleep
        self._clock = clock

    @property
    def providers(self) -> tuple[LLMProvider, ...]:
        return tuple(self._providers)

    def _available(self) -> list[LLMProvider]:
        now = self._clock()
        return [
            provider
            for provider in self._providers
            if self._cooldown_until.get(provider.name, 0.0) <= now
        ]

    def _cool(self, provider_name: str) -> None:
        self._cooldown_until[provider_name] = self._clock() + self._cooldown_seconds
        logger.warning("llm provider cooling down provider=%s", provider_name)

    async def generate(self, request: LLMRequest) -> tuple[LLMResponse, list[ProviderAttempt]]:
        attempts: list[ProviderAttempt] = []
        for provider in self._available():
            for attempt_no in range(self._max_retries + 1):
                started = time.perf_counter()
                try:
                    response = await provider.generate(request)
                except ProviderError as exc:
                    latency = _ms(started)
                    attempts.append(
                        ProviderAttempt(
                            provider=provider.name,
                            model=provider.model,
                            status=exc.usage_status,
                            latency_ms=latency,
                            error_code=exc.kind.value,
                        )
                    )
                    if exc.kind is ProviderErrorKind.RATE_LIMITED:
                        self._cool(provider.name)
                    can_retry = (
                        exc.retryable
                        and exc.kind is not ProviderErrorKind.RATE_LIMITED
                        and attempt_no < self._max_retries
                    )
                    if can_retry:
                        await self._sleep(self._retry_backoff_seconds * (attempt_no + 1))
                        continue
                    break
                latency = _ms(started)
                response = replace(
                    response,
                    provider=provider.name,
                    model=provider.model,
                    latency_ms=latency,
                )
                attempts.append(
                    ProviderAttempt(
                        provider=provider.name,
                        model=provider.model,
                        status="succeeded",
                        latency_ms=latency,
                        usage=response.usage,
                    )
                )
                return response, attempts
        raise AllProvidersFailed(attempts)

    async def stream(
        self,
        request: LLMRequest,
        *,
        on_attempt: Callable[[ProviderAttempt], None] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        attempts: list[ProviderAttempt] = []

        def report(attempt: ProviderAttempt) -> None:
            attempts.append(attempt)
            if on_attempt is not None:
                on_attempt(attempt)

        for provider in self._available():
            started = time.perf_counter()
            received_text = False
            finished = False
            provider_stream = provider.stream(request)
            try:
                try:
                    async for chunk in provider_stream:
                        if chunk.done:
                            finished = True
                            report(
                                ProviderAttempt(
                                    provider=provider.name,
                                    model=provider.model,
                                    status="succeeded",
                                    latency_ms=_ms(started),
                                    usage=chunk.usage,
                                )
                            )
                            yield LLMChunk(
                                usage=chunk.usage,
                                provider=provider.name,
                                model=provider.model,
                                done=True,
                            )
                        else:
                            received_text = True
                            yield LLMChunk(
                                text=chunk.text,
                                provider=provider.name,
                                model=provider.model,
                            )
                except ProviderError as exc:
                    report(
                        ProviderAttempt(
                            provider=provider.name,
                            model=provider.model,
                            status=exc.usage_status,
                            latency_ms=_ms(started),
                            error_code=exc.kind.value,
                        )
                    )
                    if exc.kind is ProviderErrorKind.RATE_LIMITED:
                        self._cool(provider.name)
                    if received_text:
                        # Cannot fall back without duplicating partial output.
                        raise
                    continue
            finally:
                aclose = getattr(provider_stream, "aclose", None)
                if aclose is not None:
                    await aclose()

            if finished:
                return
            # A provider that ends without a final chunk is malformed.
            report(
                ProviderAttempt(
                    provider=provider.name,
                    model=provider.model,
                    status="invalid_response",
                    latency_ms=_ms(started),
                    error_code=ProviderErrorKind.INVALID_RESPONSE.value,
                )
            )
            if received_text:
                raise ProviderError(provider.name, ProviderErrorKind.INVALID_RESPONSE)

        raise AllProvidersFailed(attempts)


def build_provider_router(settings: Settings, client: httpx.AsyncClient) -> ProviderRouter:
    """Instantiate configured providers in fallback order.

    A provider without an API key is simply not configured; it is not faked.
    """
    providers: list[LLMProvider] = []
    for name in settings.llm_provider_order:
        if name == "gemini" and settings.gemini_api_key:
            providers.append(
                GeminiProvider(
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_model,
                    client=client,
                    base_url=settings.gemini_base_url,
                    timeout_seconds=settings.llm_timeout_seconds,
                )
            )
        elif name == "groq" and settings.groq_api_key:
            providers.append(
                GroqProvider(
                    api_key=settings.groq_api_key,
                    model=settings.groq_model,
                    client=client,
                    base_url=settings.groq_base_url,
                    timeout_seconds=settings.llm_timeout_seconds,
                )
            )
    logger.info("llm providers configured: %s", [provider.name for provider in providers])
    return ProviderRouter(
        providers,
        max_retries=settings.llm_max_retries,
        retry_backoff_seconds=settings.llm_retry_backoff_seconds,
        cooldown_seconds=settings.llm_provider_cooldown_seconds,
    )
