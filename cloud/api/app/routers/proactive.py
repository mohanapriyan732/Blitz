"""Proactive suggestions and preferences. Suggestions never execute actions."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.contracts import (
    Page,
    ProactivePreferencesResponse,
    ProactivePreferencesUpdate,
    ProactiveSuggestionResponse,
)
from app.deps import CurrentUser, PaginationDep, ProactiveServiceDep
from app.errors import not_found
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/v1/proactive", tags=["proactive"], dependencies=[Depends(enforce_rate_limit)]
)


def _suggestion(record) -> ProactiveSuggestionResponse:
    return ProactiveSuggestionResponse(
        id=record.id,
        category=record.category,
        title=record.title,
        body=record.body,
        reason=record.reason,
        status=record.status,
        workflow_id=record.workflow_id,
        approval_id=record.approval_id,
        memory_id=record.memory_id,
        expires_at=record.expires_at,
        notified_at=record.notified_at,
        created_at=record.created_at,
    )


@router.get("/suggestions", response_model=Page[ProactiveSuggestionResponse])
async def list_suggestions(
    user: CurrentUser,
    service: ProactiveServiceDep,
    page: PaginationDep,
    status: Annotated[Literal["pending", "dismissed", "expired"], Query()] = "pending",
) -> Page[ProactiveSuggestionResponse]:
    records, has_more = await service.suggestions(
        user.id, status=status, limit=page.limit, offset=page.offset
    )
    return Page(
        items=[_suggestion(record) for record in records],
        limit=page.limit,
        offset=page.offset,
        has_more=has_more,
    )


@router.post("/suggestions/{suggestion_id}/dismiss", status_code=204, response_class=Response)
async def dismiss_suggestion(
    suggestion_id: UUID, user: CurrentUser, service: ProactiveServiceDep
) -> Response:
    if await service.dismiss(user.id, suggestion_id) is None:
        raise not_found("Suggestion")
    return Response(status_code=204)


@router.get("/preferences", response_model=ProactivePreferencesResponse)
async def get_preferences(
    user: CurrentUser, service: ProactiveServiceDep
) -> ProactivePreferencesResponse:
    return await service.preferences(user.id)


@router.patch("/preferences", response_model=ProactivePreferencesResponse)
async def update_preferences(
    payload: ProactivePreferencesUpdate,
    user: CurrentUser,
    service: ProactiveServiceDep,
) -> ProactivePreferencesResponse:
    return await service.update_preferences(user.id, payload)
