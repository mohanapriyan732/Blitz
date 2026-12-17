"""Groq adapter tests against mocked HTTP (no network, no real key)."""

from contextlib import asynccontextmanager

import httpx
import pytest

from app.llm import ChatMessage, LLMRequest, LLMUsage
from app.llm.errors import ProviderError, ProviderErrorKind
from app.llm.groq import GroqProvider


@asynccontextmanager
async def provider_with(handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        yield GroqProvider(
            api_key="test-key",
            model="groq-test",
            client=client,
            base_url="https://groq.test/openai/v1",
        )


def llm_request() -> LLMRequest:
    return LLMRequest(
        messages=[ChatMessage(role="user", content="hi")],
        system="be nice",
        max_output_tokens=50,
    )


async def test_generate_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://groq.test/openai/v1/chat/completions"
        assert request.headers["authorization"].startswith("Bearer ")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Hello"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 3},
            },
        )

    async with provider_with(handler) as provider:
        response = await provider.generate(llm_request())

    assert response.text == "Hello"
    assert response.provider == "groq"
    assert response.usage == LLMUsage(input_tokens=4, output_tokens=3)


@pytest.mark.parametrize(
    ("status_code", "kind"),
    [
        (429, ProviderErrorKind.RATE_LIMITED),
        (503, ProviderErrorKind.UNAVAILABLE),
        (403, ProviderErrorKind.AUTH),
    ],
)
async def test_error_statuses(status_code, kind):
    async with provider_with(
        lambda request: httpx.Response(status_code, json={"error": "raw provider detail"})
    ) as provider:
        with pytest.raises(ProviderError) as exc:
            await provider.generate(llm_request())
    assert exc.value.kind is kind
    assert "raw provider detail" not in str(exc.value)


async def test_malformed_choice_is_invalid_response():
    async with provider_with(lambda request: httpx.Response(200, json={"choices": []})) as provider:
        with pytest.raises(ProviderError) as exc:
            await provider.generate(llm_request())
    assert exc.value.kind is ProviderErrorKind.INVALID_RESPONSE


async def test_stream_success():
    body = (
        'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"lo"}}],'
        '"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\n'
        "data: [DONE]\n\n"
    )
    async with provider_with(
        lambda request: httpx.Response(
            200, content=body, headers={"content-type": "text/event-stream"}
        )
    ) as provider:
        chunks = [chunk async for chunk in provider.stream(llm_request())]

    assert "".join(chunk.text for chunk in chunks) == "Hello"
    assert chunks[-1].done is True
    assert chunks[-1].usage == LLMUsage(input_tokens=3, output_tokens=2)


async def test_stream_timeout_is_classified():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with provider_with(handler) as provider:
        with pytest.raises(ProviderError) as exc:
            _ = [chunk async for chunk in provider.stream(llm_request())]
    assert exc.value.kind is ProviderErrorKind.TIMEOUT
