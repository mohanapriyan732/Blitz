"""Provider router: bounded retries, fallback, cooldown and stream safety."""

import pytest

from app.llm import (
    AllProvidersFailed,
    ChatMessage,
    LLMRequest,
    LLMUsage,
    ProviderError,
    ProviderErrorKind,
)
from tests.fakes import FakeLLMProvider, make_router


def llm_request() -> LLMRequest:
    return LLMRequest(messages=[ChatMessage(role="user", content="hi")])


def provider_error(name: str, kind: ProviderErrorKind) -> ProviderError:
    return ProviderError(name, kind)


async def test_generate_success_records_attempt():
    provider = FakeLLMProvider(usage=LLMUsage(input_tokens=4, output_tokens=2))
    response, attempts = await make_router(provider).generate(llm_request())

    assert response.provider == "fake"
    assert response.model == "fake-model-1"
    assert len(attempts) == 1
    assert attempts[0].status == "succeeded"
    assert attempts[0].usage == LLMUsage(input_tokens=4, output_tokens=2)


async def test_generate_retries_retryable_error_once():
    provider = FakeLLMProvider(
        script=[provider_error("fake", ProviderErrorKind.UNAVAILABLE), "recovered"]
    )
    response, attempts = await make_router(provider, max_retries=1).generate(llm_request())

    assert response.text == "recovered"
    assert provider.generate_calls == 2
    assert [attempt.status for attempt in attempts] == ["failed", "succeeded"]


async def test_generate_stops_after_max_retries():
    provider = FakeLLMProvider(
        script=[
            provider_error("fake", ProviderErrorKind.UNAVAILABLE),
            provider_error("fake", ProviderErrorKind.UNAVAILABLE),
        ]
    )
    with pytest.raises(AllProvidersFailed) as exc:
        await make_router(provider, max_retries=1).generate(llm_request())

    assert provider.generate_calls == 2
    assert len(exc.value.attempts) == 2


async def test_generate_falls_back_to_next_provider():
    primary = FakeLLMProvider(
        name="primary", script=[provider_error("primary", ProviderErrorKind.UNAVAILABLE)]
    )
    secondary = FakeLLMProvider(name="secondary", script=["from secondary"])
    response, attempts = await make_router(primary, secondary).generate(llm_request())

    assert response.text == "from secondary"
    assert response.provider == "secondary"
    assert primary.generate_calls == 1
    assert [attempt.provider for attempt in attempts] == ["primary", "secondary"]


async def test_rate_limit_does_not_retry_and_cools_down():
    primary = FakeLLMProvider(
        name="primary", script=[provider_error("primary", ProviderErrorKind.RATE_LIMITED)]
    )
    secondary = FakeLLMProvider(name="secondary", script=["one", "two"])
    router = make_router(primary, secondary, max_retries=1, cooldown_seconds=60)

    await router.generate(llm_request())
    await router.generate(llm_request())

    assert primary.generate_calls == 1  # no in-request retry, then cooled down
    assert secondary.generate_calls == 2


async def test_all_providers_fail():
    first = FakeLLMProvider(
        name="one", script=[provider_error("one", ProviderErrorKind.UNAVAILABLE)]
    )
    second = FakeLLMProvider(name="two", script=[provider_error("two", ProviderErrorKind.TIMEOUT)])
    with pytest.raises(AllProvidersFailed):
        await make_router(first, second).generate(llm_request())


async def test_no_providers_configured():
    with pytest.raises(AllProvidersFailed) as exc:
        await make_router().generate(llm_request())
    assert exc.value.attempts == []


async def test_stream_success():
    provider = FakeLLMProvider(
        stream_script=["Hel", "lo"], usage=LLMUsage(input_tokens=3, output_tokens=2)
    )
    attempts = []
    chunks = [
        chunk
        async for chunk in make_router(provider).stream(llm_request(), on_attempt=attempts.append)
    ]

    assert "".join(chunk.text for chunk in chunks) == "Hello"
    assert chunks[-1].done is True
    assert chunks[-1].usage == LLMUsage(input_tokens=3, output_tokens=2)
    assert attempts[0].status == "succeeded"


async def test_stream_falls_back_before_first_chunk():
    primary = FakeLLMProvider(
        name="primary", stream_script=[provider_error("primary", ProviderErrorKind.UNAVAILABLE)]
    )
    secondary = FakeLLMProvider(name="secondary", stream_script=["from secondary"])
    chunks = [chunk async for chunk in make_router(primary, secondary).stream(llm_request())]

    assert "".join(chunk.text for chunk in chunks) == "from secondary"
    assert secondary.stream_calls == 1


async def test_stream_midstream_error_does_not_fallback():
    primary = FakeLLMProvider(
        name="primary",
        stream_script=["partial", provider_error("primary", ProviderErrorKind.UNAVAILABLE)],
    )
    secondary = FakeLLMProvider(name="secondary", stream_script=["second"])
    received = []
    with pytest.raises(ProviderError):
        async for chunk in make_router(primary, secondary).stream(llm_request()):
            received.append(chunk.text)

    assert received == ["partial"]
    assert secondary.stream_calls == 0  # no duplicate output


async def test_stream_rate_limit_cools_down():
    primary = FakeLLMProvider(
        name="primary", stream_script=[provider_error("primary", ProviderErrorKind.RATE_LIMITED)]
    )
    secondary = FakeLLMProvider(name="secondary", stream_script=["one", "two"])
    router = make_router(primary, secondary, cooldown_seconds=60)

    _ = [chunk async for chunk in router.stream(llm_request())]
    _ = [chunk async for chunk in router.stream(llm_request())]

    assert primary.stream_calls == 1
    assert secondary.stream_calls == 2


async def test_stream_without_providers():
    with pytest.raises(AllProvidersFailed):
        _ = [chunk async for chunk in make_router().stream(llm_request())]
