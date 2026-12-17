"""Gemini API adapter (REST via httpx, no vendor SDK)."""

import json
import logging
from collections.abc import AsyncIterator

import httpx

from app.llm.base import LLMChunk, LLMProvider, LLMRequest, LLMResponse, LLMUsage
from app.llm.errors import ProviderError, ProviderErrorKind, error_for_status, map_httpx_error

logger = logging.getLogger("blitz.llm.gemini")


def _usage(metadata: dict | None) -> LLMUsage:
    metadata = metadata or {}
    return LLMUsage(
        input_tokens=metadata.get("promptTokenCount"),
        output_tokens=metadata.get("candidatesTokenCount"),
    )


class GeminiProvider(LLMProvider):
    name = "gemini"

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
            raise ValueError("Gemini API key is required")
        self._api_key = api_key
        self.model = model
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    def _payload(self, request: LLMRequest) -> dict:
        contents = [
            {
                "role": "model" if message.role == "assistant" else "user",
                "parts": [{"text": message.content}],
            }
            for message in request.messages
        ]
        payload: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_output_tokens,
            },
        }
        if request.system:
            payload["systemInstruction"] = {"parts": [{"text": request.system}]}
        return payload

    def _endpoint(self, request: LLMRequest, *, stream: bool) -> tuple[str, dict]:
        method = "streamGenerateContent" if stream else "generateContent"
        url = f"{self._base_url}/models/{self.model}:{method}"
        params: dict = {}
        if stream:
            params["alt"] = "sse"
        return url, params

    def _headers(self) -> dict:
        # Header transport keeps the key out of URLs, logs and proxies.
        return {"x-goog-api-key": self._api_key}

    @staticmethod
    def _text_from_chunk(data: dict) -> str:
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError):
            return ""
        return "".join(part.get("text", "") for part in parts if isinstance(part, dict))

    async def generate(self, request: LLMRequest) -> LLMResponse:
        url, params = self._endpoint(request, stream=False)
        try:
            response = await self._client.post(
                url,
                params=params,
                headers=self._headers(),
                json=self._payload(request),
                timeout=request.timeout_seconds or self._timeout,
            )
        except httpx.HTTPError as exc:
            raise map_httpx_error(self.name, exc) from exc

        if response.status_code >= 400:
            raise error_for_status(self.name, response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(self.name, ProviderErrorKind.INVALID_RESPONSE) from exc

        text = self._text_from_chunk(data)
        if not text:
            raise ProviderError(self.name, ProviderErrorKind.INVALID_RESPONSE)
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            usage=_usage(data.get("usageMetadata")),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        url, params = self._endpoint(request, stream=True)
        usage: LLMUsage | None = None
        try:
            async with self._client.stream(
                "POST",
                url,
                params=params,
                headers=self._headers(),
                json=self._payload(request),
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
                    if data.get("usageMetadata"):
                        usage = _usage(data["usageMetadata"])
                    text = self._text_from_chunk(data)
                    if text:
                        yield LLMChunk(text=text)
        except httpx.HTTPError as exc:
            raise map_httpx_error(self.name, exc) from exc

        yield LLMChunk(usage=usage, done=True)
