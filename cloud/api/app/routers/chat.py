"""Chat endpoints: AI conversation (JSON) and SSE streaming.

The route handlers only wire dependencies and serialize; all logic lives in
``app.services.chat``.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.contracts import ChatRequest, ChatResponse, UsageResponse
from app.deps import CurrentUser
from app.errors import ApiError, ErrorCode
from app.rate_limit import enforce_rate_limit
from app.services.chat import ChatService, StreamEvent

router = APIRouter(
    prefix="/v1/conversations/{conversation_id}",
    tags=["chat"],
    dependencies=[Depends(enforce_rate_limit)],
)


def get_chat_service(request: Request) -> ChatService:
    service = getattr(request.app.state, "chat_service", None)
    if service is None:
        raise ApiError(503, ErrorCode.SERVICE_UNAVAILABLE, "The AI service is not configured.")
    return service


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]


def format_sse(event: StreamEvent) -> str:
    return f"event: {event.event}\ndata: {event.data.model_dump_json()}\n\n"


@router.post("/chat", response_model=ChatResponse)
async def chat(
    conversation_id: UUID,
    payload: ChatRequest,
    user: CurrentUser,
    service: ChatServiceDep,
) -> ChatResponse:
    result = await service.chat(user.id, conversation_id, payload)
    return ChatResponse(
        user_message=result.user_message,
        assistant_message=result.assistant_message,
        provider=result.provider,
        model=result.model,
        intent=result.intent,
        usage=UsageResponse(
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
        ),
        replayed=result.replayed,
    )


@router.post("/chat/stream")
async def chat_stream(
    conversation_id: UUID,
    payload: ChatRequest,
    user: CurrentUser,
    service: ChatServiceDep,
    request: Request,
) -> StreamingResponse:
    """Server-Sent Events: start -> delta* -> done | error.

    Validation, ownership, quota and context errors are raised before the
    stream starts and therefore use the normal JSON error envelope.
    """
    preparation = await service.prepare_stream(user.id, conversation_id, payload)
    events = service.stream_chat(user.id, preparation, is_disconnected=request.is_disconnected)
    return StreamingResponse(
        _to_sse(events),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


async def _to_sse(events):
    async for event in events:
        yield format_sse(event)
