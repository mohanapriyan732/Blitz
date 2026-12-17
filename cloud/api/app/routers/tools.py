"""Tool catalog, execution and permission endpoints.

Identity always comes from the verified JWT; the request body can never carry
a trusted user id. All database access is scoped by that identity.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Response

from app.contracts import (
    Page,
    ToolExecuteRequest,
    ToolExecutionResponse,
    ToolExecutionSummary,
    ToolInfo,
    ToolPermissionResponse,
    ToolPermissionUpdate,
)
from app.deps import (
    CurrentUser,
    DatabaseDep,
    PaginationDep,
    ToolGatewayDep,
    ToolRegistryDep,
)
from app.errors import ApiError, ErrorCode, not_found
from app.rate_limit import enforce_rate_limit
from app.repositories import tool_execution_records, tool_permissions
from app.tools.base import (
    ToolPermissionDecision,
    ToolPermissionRecord,
    ToolPermissionTier,
)
from app.tools.permissions import evaluate_permission
from app.tools.registry import RegisteredTool, ToolNotFound, ToolRegistry

router = APIRouter(prefix="/v1", tags=["tools"], dependencies=[Depends(enforce_rate_limit)])

TOOL_ID_PATTERN = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$"
ToolId = Annotated[str, Path(pattern=TOOL_ID_PATTERN)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=100)]


def _tool_info(
    registered: RegisteredTool,
    record: ToolPermissionRecord | None,
    now: datetime,
) -> ToolInfo:
    definition = registered.definition
    outcome = evaluate_permission(definition, record, now=now)
    return ToolInfo(
        tool_id=definition.tool_id,
        name=definition.name,
        description=definition.description,
        version=definition.version,
        permission=definition.permission.value,
        risk_level=definition.risk_level.value,
        requires_approval=definition.effective_requires_approval,
        enabled=definition.enabled,
        input_schema=definition.input_schema,
        output_schema=definition.output_schema,
        permission_decision=outcome.decision.value,
        available=definition.enabled and outcome.decision is ToolPermissionDecision.ALLOWED,
    )


def _resolve(registry: ToolRegistry, tool_id: str):
    try:
        return registry.resolve(tool_id)
    except ToolNotFound as exc:
        raise not_found("Tool") from exc


@router.get("/tools", response_model=list[ToolInfo])
async def list_tools(
    user: CurrentUser, db: DatabaseDep, registry: ToolRegistryDep
) -> list[ToolInfo]:
    async with db.connection() as conn:
        records = await tool_permissions.list_for_user(conn, user.id)
    by_tool = {record.tool_id: record for record in records}
    now = datetime.now(UTC)
    return [
        _tool_info(registered, by_tool.get(registered.definition.tool_id), now)
        for registered in registry.list()
    ]


@router.get("/tools/{tool_id}", response_model=ToolInfo)
async def get_tool(
    tool_id: ToolId, user: CurrentUser, db: DatabaseDep, registry: ToolRegistryDep
) -> ToolInfo:
    registered = _resolve(registry, tool_id)
    async with db.connection() as conn:
        record = await tool_permissions.get(conn, user.id, tool_id)
    return _tool_info(registered, record, datetime.now(UTC))


@router.post("/tools/{tool_id}/execute", response_model=ToolExecutionResponse)
async def execute_tool(
    tool_id: ToolId,
    payload: ToolExecuteRequest,
    user: CurrentUser,
    gateway: ToolGatewayDep,
    idempotency_key: IdempotencyKey = None,
) -> ToolExecutionResponse:
    outcome = await gateway.execute(
        user_id=user.id,
        tool_id=tool_id,
        raw_arguments=payload.arguments,
        idempotency_key=idempotency_key,
    )
    return ToolExecutionResponse(
        execution_id=outcome.execution_id,
        tool_id=outcome.tool_id,
        status="succeeded",
        output=outcome.output,
        duration_ms=outcome.duration_ms,
        replayed=outcome.replayed,
    )


@router.get("/tool-executions", response_model=Page[ToolExecutionSummary])
async def list_tool_executions(
    user: CurrentUser, db: DatabaseDep, page: PaginationDep
) -> Page[ToolExecutionSummary]:
    async with db.connection() as conn:
        records, has_more = await tool_execution_records.list_page(
            conn, user.id, limit=page.limit, offset=page.offset
        )
    return Page(
        items=[
            ToolExecutionSummary(
                execution_id=record.id,
                tool_id=record.tool_id,
                tool_version=record.tool_version,
                status=record.status,
                error_category=record.error_category,
                permission_decision=record.permission_decision,
                approval_required=record.approval_required,
                argument_hash=record.argument_hash,
                duration_ms=record.duration_ms,
                started_at=record.started_at,
                finished_at=record.finished_at,
            )
            for record in records
        ],
        limit=page.limit,
        offset=page.offset,
        has_more=has_more,
    )


@router.put("/tools/{tool_id}/permission", response_model=ToolPermissionResponse)
async def set_tool_permission(
    tool_id: ToolId,
    payload: ToolPermissionUpdate,
    user: CurrentUser,
    db: DatabaseDep,
    registry: ToolRegistryDep,
) -> ToolPermissionResponse:
    registered = _resolve(registry, tool_id)
    definition = registered.definition
    if definition.permission is ToolPermissionTier.PROHIBITED:
        raise not_found("Tool")
    if definition.permission is ToolPermissionTier.SENSITIVE:
        raise ApiError(
            403,
            ErrorCode.FORBIDDEN,
            "Sensitive tools can only be authorized through the approval flow",
        )
    if not definition.enabled:
        raise ApiError(409, ErrorCode.CONFLICT, "This tool is disabled")

    async with db.connection() as conn:
        record = await tool_permissions.upsert(
            conn, user.id, tool_id, ToolPermissionDecision(payload.decision)
        )
    return ToolPermissionResponse(
        tool_id=record.tool_id,
        decision=record.decision.value,
        expires_at=record.expires_at,
        revoked_at=record.revoked_at,
        updated_at=record.updated_at,
    )


@router.delete("/tools/{tool_id}/permission", status_code=204, response_class=Response)
async def revoke_tool_permission(
    tool_id: ToolId,
    user: CurrentUser,
    db: DatabaseDep,
    registry: ToolRegistryDep,
) -> Response:
    _resolve(registry, tool_id)
    async with db.connection() as conn:
        revoked = await tool_permissions.revoke(conn, user.id, tool_id)
    if not revoked:
        raise not_found("Tool permission")
    return Response(status_code=204)
