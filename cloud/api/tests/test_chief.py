"""Chief agent: structured output, graceful degradation, prompt separation."""

import pytest

from app.agents import Chief, ChiefIntent
from app.agents.chief import FALLBACK_TEXT
from app.llm import (
    AllProvidersFailed,
    ChatMessage,
    LLMUsage,
    ProviderError,
    ProviderErrorKind,
)
from tests.fakes import FakeLLMProvider, chief_json, make_router


def messages() -> list[ChatMessage]:
    return [ChatMessage(role="user", content="I like tea")]


async def test_respond_parses_structured_output():
    provider = FakeLLMProvider(
        script=[
            chief_json(
                intent="MEMORY_RELATED",
                memory_candidate={
                    "kind": "preference",
                    "content": "likes tea",
                    "importance": 4,
                },
                response="Noted.",
            )
        ],
        usage=LLMUsage(input_tokens=10, output_tokens=4),
    )
    result = await Chief(make_router(provider)).respond(system_prompt="sys", messages=messages())

    assert result.output.intent is ChiefIntent.MEMORY_RELATED
    assert result.output.memory_candidate is not None
    assert result.output.memory_candidate.kind == "preference"
    assert result.output.response == "Noted."
    assert result.provider == "fake"
    assert result.usage == LLMUsage(input_tokens=10, output_tokens=4)


async def test_invalid_json_degrades_without_an_extra_call():
    provider = FakeLLMProvider(script=["Just a plain answer."])
    result = await Chief(make_router(provider)).respond(system_prompt="sys", messages=messages())

    assert result.output.intent is ChiefIntent.UNKNOWN
    assert result.output.response == "Just a plain answer."
    assert result.output.memory_candidate is None
    assert provider.generate_calls == 1


async def test_partially_valid_json_keeps_the_response():
    provider = FakeLLMProvider(script=['{"intent": "NOT_AN_INTENT", "response": "Kept"}'])
    result = await Chief(make_router(provider)).respond(system_prompt="sys", messages=messages())
    assert result.output.intent is ChiefIntent.UNKNOWN
    assert result.output.response == "Kept"


async def test_empty_output_uses_fallback_text():
    provider = FakeLLMProvider(script=["   "])
    result = await Chief(make_router(provider)).respond(system_prompt="sys", messages=messages())
    assert result.output.response == FALLBACK_TEXT


async def test_system_prompt_is_separate_from_messages():
    provider = FakeLLMProvider(script=[chief_json()])
    await Chief(make_router(provider)).respond(system_prompt="SYSTEM RULES", messages=messages())

    request = provider.requests[0]
    assert request.system == "SYSTEM RULES"
    assert [message.role for message in request.messages] == ["user"]
    assert "SYSTEM RULES" not in request.messages[0].content


async def test_provider_failure_propagates():
    provider = FakeLLMProvider(script=[ProviderError("fake", ProviderErrorKind.UNAVAILABLE)])
    with pytest.raises(AllProvidersFailed):
        await Chief(make_router(provider)).respond(system_prompt="sys", messages=messages())


async def test_stream_yields_text_then_metadata():
    provider = FakeLLMProvider(
        stream_script=["a", "b"], usage=LLMUsage(input_tokens=1, output_tokens=2)
    )
    chunks = [
        chunk
        async for chunk in Chief(make_router(provider)).stream(
            system_prompt="stream sys", messages=messages()
        )
    ]

    assert "".join(chunk.text for chunk in chunks) == "ab"
    final = chunks[-1]
    assert final.done is True
    assert final.usage == LLMUsage(input_tokens=1, output_tokens=2)
    assert provider.requests[0].system == "stream sys"
