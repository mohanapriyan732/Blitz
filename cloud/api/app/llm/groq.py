"""Groq adapter (OpenAI-compatible REST via httpx, no vendor SDK)."""

import json
import logging
from collections.abc import AsyncIterator

import httpx

from app.llm.base import LLMChunk, LLMProvider, LLMRequest, LLMResponse, LLMUsage
from app.llm.errors import ProviderError, ProviderErrorKind, error_for_status, map_httpx_error

logger = logging.getLogger("blitz.llm.groq")


def _usage(payload: dict | None) -> LLMUsage:
    payload = payload or {}
    return LLMUsage(
        input_tokens=payload.get("prompt_tokens"),
        output_tokens=payload.get("completion_tokens"),
    )


class GroqProvider(LLMProvider):
    name = "groq"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        client: httpx.AsyncClient,
        base_url: str,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not api_key:
            raise ValueError("Groq API key is required")
        self._api_key = api_key
        self.model = model
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    def _payload(self, request: LLMRequest, *, stream: bool) -> dict:
        messages = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages.extend(
            {"role": message.role, "content": message.content} for message in request.messages
        )
        payload: dict = {
            "model": self.model,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "stream": stream,
        }
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._api_key}"}

    async def generate(self, request: LLMRequest) -> LLMResponse:
        try:
            response = await self._client.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=self._payload(request, stream=False),
                timeout=request.timeout_seconds or self._timeout,
            )
        except httpx.HTTPError as exc:
            raise map_httpx_error(self.name, exc) from exc

        if response.status_code >= 400:
            raise error_for_status(self.name, response.status_code)
        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(self.name, ProviderErrorKind.INVALID_RESPONSE) from exc
        if not isinstance(text, str) or not text:
            raise ProviderError(self.name, ProviderErrorKind.INVALID_RESPONSE)
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            usage=_usage(data.get("usage")),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        usage: LLMUsage | None = None
        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=self._payload(request, stream=True),
                timeout=request.timeout_seconds or self._timeout,
            ) as response:
                if response.status_code >= 400:
                    raise error_for_status(self.name, response.status_code)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[len("data:") :].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        raise ProviderError(self.name, ProviderErrorKind.INVALID_RESPONSE) from exc
                    if data.get("usage"):
                        usage = _usage(data["usage"])
                    choices = data.get("choices") or []
                    if choices:
                        text = (choices[0].get("delta") or {}).get("content")
                        if text:
                            yield LLMChunk(text=text)
        except httpx.HTTPError as exc:
            raise map_httpx_error(self.name, exc) from exc

        yield LLMChunk(usage=usage, done=True)
