"""Conversation engine.

Flow (non-streaming):
  verified user -> conversation ownership -> persist user message
  -> quota -> context + memories -> Chief -> persist assistant reply + usage

Streaming splits the same flow into ``prepare_stream`` (can fail with a normal
HTTP error before the response starts) and ``stream_prepared`` (emits SSE
events). An assistant message is only persisted after the stream completes.
"""

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel

from app.agents import Chief, ChiefOutput
from app.config import Settings
from app.contracts import (
    ChatRequest,
    ChatStreamDelta,
    ChatStreamDone,
    ChatStreamError,
    ChatStreamStart,
    MessageResponse,
    UsageResponse,
)
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.llm import (
    AllProvidersFailed,
    LLMUsage,
    ProviderAttempt,
    ProviderError,
    ProviderErrorKind,
)
from app.repositories import conversations, messages, profiles, provider_usage
from app.services.context import BuiltContext, ContextBuilder, ContextTooLarge
from app.services.memory import MemoryService

logger = logging.getLogger("blitz.chat")

_ERROR_CODE_BY_KIND = {
    ProviderErrorKind.RATE_LIMITED: ErrorCode.PROVIDER_RATE_LIMITED,
    ProviderErrorKind.TIMEOUT: ErrorCode.PROVIDER_TIMEOUT,
    ProviderErrorKind.INVALID_RESPONSE: ErrorCode.PROVIDER_INVALID_RESPONSE,
}


@dataclass(frozen=True)
class ChatResult:
    user_message: MessageResponse
    assistant_message: MessageResponse
    provider: str
    model: str
    intent: str | None
    usage: LLMUsage
    replayed: bool


@dataclass(frozen=True)
class StreamEvent:
    event: str  # start | delta | done | error
    data: BaseModel


@dataclass(frozen=True)
class StreamPreparation:
    conversation_id: UUID
    user_message: MessageResponse
    existing_reply: MessageResponse | None
    context: BuiltContext | None


def _provider_api_error(exc: AllProvidersFailed) -> ApiError:
    kinds = {
        ProviderErrorKind(attempt.error_code)
        for attempt in exc.attempts
        if attempt.error_code in set(ProviderErrorKind)
    }
    if not exc.attempts:
        return ApiError(
            503,
            ErrorCode.PROVIDER_UNAVAILABLE,
            "No AI provider is configured or available.",
        )
    if kinds and kinds <= {ProviderErrorKind.RATE_LIMITED}:
        return ApiError(
            429,
            ErrorCode.PROVIDER_RATE_LIMITED,
            "The AI provider is rate limited. Try again shortly.",
        )
    if kinds == {ProviderErrorKind.TIMEOUT}:
        return ApiError(504, ErrorCode.PROVIDER_TIMEOUT, "The AI provider timed out.")
    if kinds == {ProviderErrorKind.INVALID_RESPONSE}:
        return ApiError(
            502,
            ErrorCode.PROVIDER_INVALID_RESPONSE,
            "The AI provider returned an invalid response.",
        )
    return ApiError(
        503, ErrorCode.PROVIDER_UNAVAILABLE, "The AI provider is unavailable right now."
    )


def _usage_response(usage: LLMUsage | None) -> UsageResponse:
    return UsageResponse(
        input_tokens=usage.input_tokens if usage else None,
        output_tokens=usage.output_tokens if usage else None,
    )


class ChatService:
    def __init__(
        self,
        *,
        db: Database,
        chief: Chief,
        memory: MemoryService,
        context_builder: ContextBuilder,
        settings: Settings,
    ) -> None:
        self._db = db
        self._chief = chief
        self._memory = memory
        self._context_builder = context_builder
        self._settings = settings

    # -- shared steps -------------------------------------------------------

    async def _resolve_user_message(
        self, user_id: UUID, conversation_id: UUID, payload: ChatRequest
    ) -> tuple[MessageResponse, MessageResponse | None]:
        """Persist the user message (idempotently) and find an existing reply."""
        async with self._db.transaction() as conn:
            if not await conversations.exists(conn, user_id, conversation_id):
                raise not_found("Conversation")
            user_message, _ = await messages.create_user_message(
                conn,
                user_id=user_id,
                conversation_id=conversation_id,
                content=payload.content,
                client_message_id=payload.client_message_id,
            )
            reply = await messages.get_reply_for(conn, user_id, conversation_id, user_message.id)
        return user_message, reply

    async def _ensure_quota(self, user_id: UUID) -> None:
        async with self._db.connection() as conn:
            profile = await profiles.get_by_user_id(conn, user_id)
            limit = (
                profile.daily_ai_request_limit
                if profile and profile.daily_ai_request_limit
                else self._settings.llm_daily_requests_per_user
            )
            used = await provider_usage.count_succeeded_today(conn, user_id)
        if used >= limit:
            raise ApiError(
                429,
                ErrorCode.QUOTA_EXCEEDED,
                "Daily AI request limit reached. Try again tomorrow.",
            )

    async def _build_context(
        self, user_id: UUID, user_message: MessageResponse, *, streaming: bool
    ) -> BuiltContext:
        async with self._db.connection() as conn:
            history = await messages.list_before(
                conn,
                user_id,
                user_message.conversation_id,
                before_id=user_message.id,
                limit=self._settings.context_max_messages,
            )
            remembered = await self._memory.retrieve(
                conn,
                user_id,
                user_message.content,
                limit=self._settings.memory_context_limit,
            )
        try:
            return self._context_builder.build(
                system_prompt=Chief.system_prompt(streaming=streaming),
                history=history,
                memories=remembered,
                current_message=user_message.content,
            )
        except ContextTooLarge as exc:
            raise ApiError(
                422,
                ErrorCode.CONTEXT_TOO_LARGE,
                "The conversation context is too large. Start a new conversation "
                "or shorten the message.",
            ) from exc

    async def _record_attempts(self, user_id: UUID, attempts: list[ProviderAttempt]) -> None:
        if not attempts:
            return
        try:
            async with self._db.connection() as conn:
                await provider_usage.record_attempts(conn, user_id, attempts)
        except Exception:  # never mask the chat outcome
            logger.warning("provider usage recording failed")

    async def _persist_reply(
        self,
        user_id: UUID,
        user_message: MessageResponse,
        *,
        content: str,
        provider: str,
        model: str,
        output_tokens: int | None,
    ) -> MessageResponse:
        async with self._db.transaction() as conn:
            assistant, _ = await messages.create_assistant_message(
                conn,
                user_id=user_id,
                conversation_id=user_message.conversation_id,
                content=content,
                reply_to_message_id=user_message.id,
                provider=provider,
                model=model,
                token_count=output_tokens,
            )
            await conversations.touch_last_message(
                conn, user_id, user_message.conversation_id, assistant.created_at
            )
        return assistant

    async def _capture_memory(
        self, user_id: UUID, source_message_id: UUID, output: ChiefOutput
    ) -> None:
        if output.memory_candidate is None:
            return
        try:
            async with self._db.connection() as conn:
                await self._memory.remember_from_conversation(
                    conn, user_id, source_message_id, output.memory_candidate
                )
        except Exception:
            # Memory capture is secondary: the reply already exists.
            logger.warning("memory capture failed")

    # -- non-streaming ------------------------------------------------------

    async def chat(self, user_id: UUID, conversation_id: UUID, payload: ChatRequest) -> ChatResult:
        user_message, existing_reply = await self._resolve_user_message(
            user_id, conversation_id, payload
        )
        if existing_reply is not None:
            return ChatResult(
                user_message=user_message,
                assistant_message=existing_reply,
                provider=existing_reply.provider or "",
                model=existing_reply.model or "",
                intent=None,
                usage=LLMUsage(),
                replayed=True,
            )

        await self._ensure_quota(user_id)
        context = await self._build_context(user_id, user_message, streaming=False)

        provider_started = time.perf_counter()
        try:
            chief_result = await self._chief.respond(
                system_prompt=context.system_prompt, messages=context.messages
            )
        except AllProvidersFailed as exc:
            await self._record_attempts(user_id, exc.attempts)
            raise _provider_api_error(exc) from exc
        provider_ms = (time.perf_counter() - provider_started) * 1000
        await self._record_attempts(user_id, chief_result.attempts)

        assistant = await self._persist_reply(
            user_id,
            user_message,
            content=chief_result.output.response,
            provider=chief_result.provider,
            model=chief_result.model,
            output_tokens=chief_result.usage.output_tokens,
        )
        await self._capture_memory(user_id, user_message.id, chief_result.output)

        logger.info(
            "chat_completed conversation_id=%s provider=%s intent=%s "
            "provider_ms=%.1f history=%d memories=%d",
            conversation_id,
            chief_result.provider,
            chief_result.output.intent.value,
            provider_ms,
            context.included_history,
            len(context.memory_ids),
        )
        return ChatResult(
            user_message=user_message,
            assistant_message=assistant,
            provider=chief_result.provider,
            model=chief_result.model,
            intent=chief_result.output.intent.value,
            usage=chief_result.usage,
            replayed=False,
        )

    # -- streaming ----------------------------------------------------------

    async def prepare_stream(
        self, user_id: UUID, conversation_id: UUID, payload: ChatRequest
    ) -> StreamPreparation:
        """Everything that can fail with a normal HTTP error, before SSE starts."""
        user_message, existing_reply = await self._resolve_user_message(
            user_id, conversation_id, payload
        )
        if existing_reply is not None:
            return StreamPreparation(
                conversation_id=conversation_id,
                user_message=user_message,
                existing_reply=existing_reply,
                context=None,
            )
        await self._ensure_quota(user_id)
        context = await self._build_context(user_id, user_message, streaming=True)
        return StreamPreparation(
            conversation_id=conversation_id,
            user_message=user_message,
            existing_reply=None,
            context=context,
        )

    async def stream_chat(
        self,
        user_id: UUID,
        preparation: StreamPreparation,
        *,
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(
            "start",
            ChatStreamStart(
                conversation_id=preparation.conversation_id,
                user_message_id=preparation.user_message.id,
            ),
        )

        if preparation.existing_reply is not None:
            reply = preparation.existing_reply
            yield StreamEvent(
                "done",
                ChatStreamDone(
                    assistant_message=reply,
                    provider=reply.provider or "",
                    model=reply.model or "",
                    usage=UsageResponse(),
                ),
            )
            return

        assert preparation.context is not None
        context = preparation.context
        attempts: list[ProviderAttempt] = []
        parts: list[str] = []
        provider = model = ""
        usage: LLMUsage | None = None
        disconnected = False
        started = time.perf_counter()

        stream = self._chief.stream(
            system_prompt=context.system_prompt,
            messages=context.messages,
            on_attempt=attempts.append,
        )
        try:
            async for chunk in stream:
                provider = chunk.provider or provider
                model = chunk.model or model
                if chunk.done:
                    usage = chunk.usage
                    break
                if await is_disconnected():
                    disconnected = True
                    break
                parts.append(chunk.text)
                yield StreamEvent("delta", ChatStreamDelta(text=chunk.text))
        except AllProvidersFailed as exc:
            await self._record_attempts(user_id, exc.attempts)
            api_error = _provider_api_error(exc)
            yield StreamEvent(
                "error", ChatStreamError(code=api_error.code, message=api_error.detail)
            )
            return
        except ProviderError as exc:
            await self._record_attempts(user_id, attempts)
            yield StreamEvent(
                "error",
                ChatStreamError(
                    code=_ERROR_CODE_BY_KIND.get(exc.kind, ErrorCode.PROVIDER_UNAVAILABLE),
                    message="The AI provider failed while generating a response.",
                ),
            )
            return
        finally:
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                await aclose()

        if disconnected:
            await self._record_disconnect(
                user_id, provider, model, (time.perf_counter() - started) * 1000
            )
            logger.info("chat_stream_disconnected conversation_id=%s", preparation.conversation_id)
            return

        await self._record_attempts(user_id, attempts)

        text = "".join(parts).strip()
        if not text:
            yield StreamEvent(
                "error",
                ChatStreamError(
                    code=ErrorCode.PROVIDER_INVALID_RESPONSE,
                    message="The AI provider returned an empty response.",
                ),
            )
            return

        assistant = await self._persist_reply(
            user_id,
            preparation.user_message,
            content=text,
            provider=provider,
            model=model,
            output_tokens=usage.output_tokens if usage else None,
        )
        yield StreamEvent(
            "done",
            ChatStreamDone(
                assistant_message=assistant,
                provider=provider,
                model=model,
                usage=_usage_response(usage),
            ),
        )
        logger.info(
            "chat_stream_completed conversation_id=%s provider=%s duration_ms=%.1f",
            preparation.conversation_id,
            provider,
            (time.perf_counter() - started) * 1000,
        )

    async def _record_disconnect(
        self, user_id: UUID, provider: str, model: str, elapsed_ms: float
    ) -> None:
        try:
            async with self._db.connection() as conn:
                await provider_usage.record_failure(
                    conn,
                    user_id,
                    provider=provider or "unknown",
                    model=model,
                    task_class="chat",
                    error_code="CLIENT_DISCONNECTED",
                    latency_ms=int(elapsed_ms),
                )
        except Exception:
            logger.warning("disconnect usage recording failed")
