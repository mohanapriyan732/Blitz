"""Gemini adapter tests against mocked HTTP (no network, no real key)."""

from contextlib import asynccontextmanager

import httpx
import pytest

from app.llm import ChatMessage, LLMRequest, LLMUsage
from app.llm.errors import ProviderError, ProviderErrorKind
from app.llm.gemini import GeminiProvider


@asynccontextmanager
async def provider_with(handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        yield GeminiProvider(
            api_key="test-key",
            model="gemini-test",
            client=client,
            base_url="https://gemini.test/v1beta",
        )


def llm_request() -> LLMRequest:
    return LLMRequest(
        messages=[ChatMessage(role="user", content="hi")],
        system="be nice",
        max_output_tokens=50,
        temperature=0.1,
    )


async def test_generate_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert "models/gemini-test:generateContent" in str(request.url)
        # The key travels in a header, never in the URL.
        assert request.headers["x-goog-api-key"] == "test-key"
        assert "test-key" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Hello"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 5,
                    "candidatesTokenCount": 2,
                },
            },
        )

    async with provider_with(handler) as provider:
        response = await provider.generate(llm_request())

    assert response.text == "Hello"
    assert response.provider == "gemini"
    assert response.usage == LLMUsage(input_tokens=5, output_tokens=2)


@pytest.mark.parametrize(
    ("status_code", "kind"),
    [
        (429, ProviderErrorKind.RATE_LIMITED),
        (500, ProviderErrorKind.UNAVAILABLE),
        (401, ProviderErrorKind.AUTH),
        (400, ProviderErrorKind.INVALID_REQUEST),
    ],
)
async def test_error_statuses(status_code, kind):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": "provider secret detail"})

    async with provider_with(handler) as provider:
        with pytest.raises(ProviderError) as exc:
            await provider.generate(llm_request())

    assert exc.value.kind is kind
    assert "provider secret detail" not in str(exc.value)
    assert "test-key" not in str(exc.value)


async def test_timeout_is_classified():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with provider_with(handler) as provider:
        with pytest.raises(ProviderError) as exc:
            await provider.generate(llm_request())
    assert exc.value.kind is ProviderErrorKind.TIMEOUT


async def test_malformed_body_is_invalid_response():
    async with provider_with(lambda request: httpx.Response(200, text="not-json")) as provider:
        with pytest.raises(ProviderError) as exc:
            await provider.generate(llm_request())
    assert exc.value.kind is ProviderErrorKind.INVALID_RESPONSE


async def test_missing_candidates_is_invalid_response():
    response = {"promptFeedback": {"blockReason": "SAFETY"}}
    async with provider_with(lambda request: httpx.Response(200, json=response)) as provider:
        with pytest.raises(ProviderError) as exc:
            await provider.generate(llm_request())
    assert exc.value.kind is ProviderErrorKind.INVALID_RESPONSE


async def test_stream_success():
    body = (
        'data: {"candidates":[{"content":{"parts":[{"text":"Hel"}]}}]}\n\n'
        'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]}}],'
        '"usageMetadata":{"promptTokenCount":3,"candidatesTokenCount":2}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert "streamGenerateContent" in str(request.url)
        assert "alt=sse" in str(request.url)
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    async with provider_with(handler) as provider:
        chunks = [chunk async for chunk in provider.stream(llm_request())]

    assert "".join(chunk.text for chunk in chunks) == "Hello"
    final = chunks[-1]
    assert final.done is True
    assert final.usage == LLMUsage(input_tokens=3, output_tokens=2)


async def test_stream_error_status():
    async with provider_with(lambda request: httpx.Response(429)) as provider:
        with pytest.raises(ProviderError) as exc:
            _ = [chunk async for chunk in provider.stream(llm_request())]
    assert exc.value.kind is ProviderErrorKind.RATE_LIMITED
