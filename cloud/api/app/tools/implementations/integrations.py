"""Calendar and email tools.

Every executor resolves the caller's Google token from the database (owner from
the JWT), calls a provider client and returns a typed result. The LLM sees only
tool schemas/results; it can never execute Android or Google operations itself.
Sensitive operations (send mail, cancel events) are SENSITIVE tier, so the
gateway requires a single-use human approval bound to the argument hash.
"""

from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.integrations.google import GoogleApiError, GoogleCalendarClient, GoogleGmailClient
from app.integrations.oauth import IntegrationNotConnected, IntegrationProviderError
from app.integrations.service import IntegrationService
from app.tools.base import (
    IdempotencyMode,
    ToolContext,
    ToolDefinition,
    ToolExecutionFailure,
    ToolFailureCategory,
    ToolPermissionTier,
    ToolResult,
    ToolRiskLevel,
)

_TIMEOUT = 15.0


def _zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown IANA timezone") from exc
    return value


def _tool_error(exc: Exception) -> ToolExecutionFailure:
    if isinstance(exc, ToolExecutionFailure):
        return exc
    if isinstance(exc, IntegrationNotConnected):
        return ToolExecutionFailure(
            ToolFailureCategory.PERMANENT,
            "Connect your Google account in Integrations first",
        )
    if isinstance(exc, IntegrationProviderError):
        if exc.retryable:
            return ToolExecutionFailure(
                ToolFailureCategory.TEMPORARY, "Google is temporarily unavailable"
            )
        return ToolExecutionFailure(
            ToolFailureCategory.PERMANENT, "Google authorization failed; reconnect the account"
        )
    if isinstance(exc, GoogleApiError):
        if exc.retryable:
            return ToolExecutionFailure(
                ToolFailureCategory.TEMPORARY, "Google is temporarily unavailable"
            )
        if exc.reauth:
            return ToolExecutionFailure(
                ToolFailureCategory.PERMANENT, "Google access expired; reconnect the account"
            )
        return ToolExecutionFailure(ToolFailureCategory.PERMANENT, "Google request failed")
    return ToolExecutionFailure(ToolFailureCategory.PERMANENT, "Integration request failed")


async def _token(context: ToolContext) -> str:
    try:
        return await IntegrationService(context.db, context.settings).access_token(context.user_id)
    except Exception as exc:
        raise _tool_error(exc) from exc


def _parse_moment(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _overlaps(a_start: datetime, a_end: datetime, b_start: str, b_end: str) -> bool:
    start = _parse_moment(b_start)
    end = _parse_moment(b_end)
    if start is None or end is None:
        return False
    return a_start < end and start < a_end


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------


class CalendarEventsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    calendar_id: str = Field(default="primary", min_length=1, max_length=200)
    time_min: datetime
    time_max: datetime
    max_results: int = Field(default=20, ge=1, le=50)


class CalendarEventItem(BaseModel):
    id: str
    summary: str
    start: str
    end: str
    location: str | None = None
    status: str = "confirmed"


class CalendarEventsOutput(BaseModel):
    items: list[CalendarEventItem]
    count: int


CALENDAR_EVENTS = ToolDefinition(
    tool_id="calendar.events",
    name="List calendar events",
    description="List upcoming events of the user's Google Calendar in a time range.",
    version="1.0.0",
    permission=ToolPermissionTier.READ_ONLY,
    risk_level=ToolRiskLevel.LOW,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=20.0,
    input_model=CalendarEventsInput,
    output_model=CalendarEventsOutput,
    rate_limit_per_minute=30,
)


async def execute_calendar_events(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = CalendarEventsInput.model_validate(arguments)
    if args.time_max <= args.time_min:
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "time_max must be after time_min")
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            events = await GoogleCalendarClient(http, token).list_events(
                calendar_id=args.calendar_id,
                time_min=args.time_min,
                time_max=args.time_max,
                max_results=args.max_results,
            )
    except Exception as exc:
        raise _tool_error(exc) from exc
    items = [
        CalendarEventItem(
            id=event.id,
            summary=event.summary,
            start=event.start,
            end=event.end,
            location=event.location,
            status=event.status,
        )
        for event in events
    ]
    return ToolResult(
        output=CalendarEventsOutput(items=items, count=len(items)),
        metadata={"result_count": len(items)},
    )


class CalendarAvailabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    time_min: datetime
    time_max: datetime
    calendar_ids: list[str] = Field(default_factory=lambda: ["primary"], max_length=10)


class BusySlot(BaseModel):
    calendar_id: str | None = None
    start: str | None = None
    end: str | None = None


class CalendarAvailabilityOutput(BaseModel):
    busy: list[BusySlot]
    count: int


CALENDAR_AVAILABILITY = ToolDefinition(
    tool_id="calendar.availability",
    name="Check calendar availability",
    description="Free/busy slots for the user's calendars in a time range.",
    version="1.0.0",
    permission=ToolPermissionTier.READ_ONLY,
    risk_level=ToolRiskLevel.LOW,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=20.0,
    input_model=CalendarAvailabilityInput,
    output_model=CalendarAvailabilityOutput,
    rate_limit_per_minute=30,
)


async def execute_calendar_availability(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = CalendarAvailabilityInput.model_validate(arguments)
    if args.time_max <= args.time_min:
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "time_max must be after time_min")
    if not args.calendar_ids:
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "calendar_ids is empty")
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            slots = await GoogleCalendarClient(http, token).availability(
                time_min=args.time_min,
                time_max=args.time_max,
                calendar_ids=args.calendar_ids,
            )
    except Exception as exc:
        raise _tool_error(exc) from exc
    busy = [BusySlot(**slot) for slot in slots]
    return ToolResult(
        output=CalendarAvailabilityOutput(busy=busy, count=len(busy)),
        metadata={"result_count": len(busy)},
    )


class CalendarCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=200)
    start: datetime
    end: datetime
    timezone: str = "UTC"
    calendar_id: str = Field(default="primary", min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    location: str | None = Field(default=None, max_length=300)
    allow_conflict: bool = False

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str) -> str:
        return _zone(value)


class CalendarCreateOutput(BaseModel):
    created: bool
    event: CalendarEventItem | None = None
    conflicts: list[CalendarEventItem] = Field(default_factory=list)


CALENDAR_CREATE = ToolDefinition(
    tool_id="calendar.create",
    name="Create calendar event",
    description="Create a Google Calendar event, reporting conflicts instead of double-booking.",
    version="1.0.0",
    permission=ToolPermissionTier.REVERSIBLE,
    risk_level=ToolRiskLevel.MEDIUM,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=25.0,
    input_model=CalendarCreateInput,
    output_model=CalendarCreateOutput,
    rate_limit_per_minute=20,
)


async def execute_calendar_create(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = CalendarCreateInput.model_validate(arguments)
    if args.end <= args.start:
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "end must be after start")
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            client = GoogleCalendarClient(http, token)
            existing = await client.list_events(
                calendar_id=args.calendar_id,
                time_min=args.start,
                time_max=args.end,
                max_results=50,
            )
            conflicts = [
                CalendarEventItem(
                    id=event.id,
                    summary=event.summary,
                    start=event.start,
                    end=event.end,
                    location=event.location,
                    status=event.status,
                )
                for event in existing
                if event.status != "cancelled"
                and _overlaps(args.start, args.end, event.start, event.end)
            ]
            if conflicts and not args.allow_conflict:
                return ToolResult(
                    output=CalendarCreateOutput(created=False, conflicts=conflicts),
                    metadata={"created": False, "conflicts": len(conflicts)},
                )
            event = await client.create_event(
                calendar_id=args.calendar_id,
                summary=args.summary,
                start=args.start,
                end=args.end,
                timezone=args.timezone,
                description=args.description,
                location=args.location,
            )
    except Exception as exc:
        raise _tool_error(exc) from exc
    item = CalendarEventItem(
        id=event.id,
        summary=event.summary,
        start=event.start,
        end=event.end,
        location=event.location,
        status=event.status,
    )
    return ToolResult(output=CalendarCreateOutput(created=True, event=item))


class CalendarUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=500)
    calendar_id: str = Field(default="primary", min_length=1, max_length=200)
    summary: str | None = Field(default=None, min_length=1, max_length=200)
    start: datetime | None = None
    end: datetime | None = None
    timezone: str | None = None
    description: str | None = Field(default=None, max_length=2_000)
    location: str | None = Field(default=None, max_length=300)
    allow_conflict: bool = False

    @field_validator("timezone")
    @classmethod
    def _zone_opt(cls, value: str | None) -> str | None:
        return _zone(value) if value else None

    @model_validator(mode="after")
    def _times_together(self) -> "CalendarUpdateInput":
        if (self.start is None) != (self.end is None):
            raise ValueError("start and end must be provided together")
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class CalendarUpdateOutput(BaseModel):
    updated: bool
    event: CalendarEventItem | None = None
    conflicts: list[CalendarEventItem] = Field(default_factory=list)


CALENDAR_UPDATE = ToolDefinition(
    tool_id="calendar.update",
    name="Update calendar event",
    description="Reschedule or edit a Google Calendar event.",
    version="1.0.0",
    permission=ToolPermissionTier.REVERSIBLE,
    risk_level=ToolRiskLevel.MEDIUM,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=25.0,
    input_model=CalendarUpdateInput,
    output_model=CalendarUpdateOutput,
    rate_limit_per_minute=20,
)


async def execute_calendar_update(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = CalendarUpdateInput.model_validate(arguments)
    fields = {
        key: value
        for key, value in {
            "summary": args.summary,
            "start": args.start,
            "end": args.end,
            "description": args.description,
            "location": args.location,
        }.items()
        if value is not None
    }
    if not fields:
        raise ToolExecutionFailure(ToolFailureCategory.PERMANENT, "Nothing to update")
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            client = GoogleCalendarClient(http, token)
            conflicts: list[CalendarEventItem] = []
            if args.start is not None and args.end is not None:
                existing = await client.list_events(
                    calendar_id=args.calendar_id,
                    time_min=args.start,
                    time_max=args.end,
                    max_results=50,
                )
                conflicts = [
                    CalendarEventItem(
                        id=event.id,
                        summary=event.summary,
                        start=event.start,
                        end=event.end,
                        location=event.location,
                        status=event.status,
                    )
                    for event in existing
                    if event.id != args.event_id
                    and event.status != "cancelled"
                    and _overlaps(args.start, args.end, event.start, event.end)
                ]
                if conflicts and not args.allow_conflict:
                    return ToolResult(
                        output=CalendarUpdateOutput(updated=False, conflicts=conflicts),
                        metadata={"updated": False, "conflicts": len(conflicts)},
                    )
            event = await client.update_event(
                calendar_id=args.calendar_id,
                event_id=args.event_id,
                fields=fields,
                timezone=args.timezone,
            )
    except Exception as exc:
        raise _tool_error(exc) from exc
    item = CalendarEventItem(
        id=event.id,
        summary=event.summary,
        start=event.start,
        end=event.end,
        location=event.location,
        status=event.status,
    )
    return ToolResult(output=CalendarUpdateOutput(updated=True, event=item))


class CalendarCancelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=500)
    calendar_id: str = Field(default="primary", min_length=1, max_length=200)


class CalendarCancelOutput(BaseModel):
    cancelled: bool


CALENDAR_CANCEL = ToolDefinition(
    tool_id="calendar.cancel",
    name="Cancel calendar event",
    description="Cancel a Google Calendar event. Always requires human approval.",
    version="1.0.0",
    permission=ToolPermissionTier.SENSITIVE,
    risk_level=ToolRiskLevel.HIGH,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=20.0,
    input_model=CalendarCancelInput,
    output_model=CalendarCancelOutput,
    rate_limit_per_minute=10,
)


async def execute_calendar_cancel(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = CalendarCancelInput.model_validate(arguments)
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            cancelled = await GoogleCalendarClient(http, token).cancel_event(
                calendar_id=args.calendar_id, event_id=args.event_id
            )
    except Exception as exc:
        raise _tool_error(exc) from exc
    return ToolResult(output=CalendarCancelOutput(cancelled=cancelled))


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------


class EmailSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=500)
    max_results: int = Field(default=10, ge=1, le=20)


class EmailRef(BaseModel):
    id: str
    thread_id: str | None = None


class EmailSearchOutput(BaseModel):
    messages: list[EmailRef]
    count: int


EMAIL_SEARCH = ToolDefinition(
    tool_id="email.search",
    name="Search email",
    description="Search the user's Gmail metadata with a Gmail query.",
    version="1.0.0",
    permission=ToolPermissionTier.READ_ONLY,
    risk_level=ToolRiskLevel.LOW,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=20.0,
    input_model=EmailSearchInput,
    output_model=EmailSearchOutput,
    rate_limit_per_minute=30,
)


async def execute_email_search(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = EmailSearchInput.model_validate(arguments)
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            found = await GoogleGmailClient(http, token).search(
                args.query, max_results=args.max_results
            )
    except Exception as exc:
        raise _tool_error(exc) from exc
    refs = [EmailRef(id=item["id"], thread_id=item.get("thread_id")) for item in found]
    return ToolResult(
        output=EmailSearchOutput(messages=refs, count=len(refs)),
        metadata={"result_count": len(refs)},
    )


class EmailReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: str | None = Field(default=None, min_length=1, max_length=200)
    thread_id: str | None = Field(default=None, min_length=1, max_length=200)
    include_body: bool = False

    @model_validator(mode="after")
    def _one_target(self) -> "EmailReadInput":
        if (self.message_id is None) == (self.thread_id is None):
            raise ValueError("Provide exactly one of message_id or thread_id")
        return self


class EmailAttachmentMeta(BaseModel):
    filename: str | None = None
    mime_type: str | None = None
    size: int | None = None


class EmailMessageItem(BaseModel):
    id: str | None = None
    thread_id: str | None = None
    subject: str | None = None
    from_address: str | None = None
    to: str | None = None
    date: str | None = None
    snippet: str | None = None
    body: str | None = None
    attachments: list[EmailAttachmentMeta] = Field(default_factory=list)


class EmailReadOutput(BaseModel):
    messages: list[EmailMessageItem]
    count: int


EMAIL_READ = ToolDefinition(
    tool_id="email.read",
    name="Read email",
    description="Read one message or a whole thread (metadata by default; body on request).",
    version="1.0.0",
    permission=ToolPermissionTier.READ_ONLY,
    risk_level=ToolRiskLevel.MEDIUM,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=25.0,
    input_model=EmailReadInput,
    output_model=EmailReadOutput,
    rate_limit_per_minute=30,
)


def _message_item(raw: dict[str, Any]) -> EmailMessageItem:
    return EmailMessageItem(
        id=raw.get("id"),
        thread_id=raw.get("thread_id"),
        subject=raw.get("subject"),
        from_address=raw.get("from"),
        to=raw.get("to"),
        date=raw.get("date"),
        snippet=raw.get("snippet"),
        body=raw.get("body"),
        attachments=[EmailAttachmentMeta(**item) for item in raw.get("attachments", [])],
    )


async def execute_email_read(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = EmailReadInput.model_validate(arguments)
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            client = GoogleGmailClient(http, token)
            if args.message_id:
                raw = [await client.get_message(args.message_id, include_body=args.include_body)]
            else:
                raw = await client.get_thread(args.thread_id or "", include_body=args.include_body)
    except Exception as exc:
        raise _tool_error(exc) from exc
    items = [_message_item(item) for item in raw]
    return ToolResult(
        output=EmailReadOutput(messages=items, count=len(items)),
        metadata={"result_count": len(items)},
    )


class EmailDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["create", "update"]
    draft_id: str | None = Field(default=None, min_length=1, max_length=200)
    to: str | None = Field(default=None, max_length=320)
    subject: str | None = Field(default=None, max_length=500)
    body: str | None = Field(default=None, max_length=20_000)
    thread_id: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _draft_id(self) -> "EmailDraftInput":
        if self.action == "update" and not self.draft_id:
            raise ValueError("draft_id is required to update a draft")
        return self


class EmailDraftOutput(BaseModel):
    action: str
    draft_id: str | None = None
    message_id: str | None = None


EMAIL_DRAFT = ToolDefinition(
    tool_id="email.draft",
    name="Create or edit email draft",
    description="Create or edit a Gmail draft. Nothing is sent.",
    version="1.0.0",
    permission=ToolPermissionTier.REVERSIBLE,
    risk_level=ToolRiskLevel.MEDIUM,
    idempotency=IdempotencyMode.SUPPORTED,
    timeout_seconds=25.0,
    input_model=EmailDraftInput,
    output_model=EmailDraftOutput,
    rate_limit_per_minute=20,
)


async def execute_email_draft(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = EmailDraftInput.model_validate(arguments)
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            client = GoogleGmailClient(http, token)
            if args.action == "create":
                raw = await client.create_draft(
                    to=args.to,
                    subject=args.subject,
                    body=args.body,
                    thread_id=args.thread_id,
                )
            else:
                raw = await client.update_draft(
                    args.draft_id or "",
                    to=args.to,
                    subject=args.subject,
                    body=args.body,
                    thread_id=args.thread_id,
                )
    except Exception as exc:
        raise _tool_error(exc) from exc
    return ToolResult(
        output=EmailDraftOutput(
            action=args.action, draft_id=raw.get("id"), message_id=raw.get("message_id")
        )
    )


class EmailSendInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["send_draft", "send", "reply"]
    draft_id: str | None = Field(default=None, min_length=1, max_length=200)
    to: str | None = Field(default=None, max_length=320)
    subject: str | None = Field(default=None, max_length=500)
    body: str | None = Field(default=None, max_length=20_000)
    thread_id: str | None = Field(default=None, max_length=200)
    in_reply_to: str | None = Field(default=None, max_length=500)
    references: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def _required(self) -> "EmailSendInput":
        if self.action == "send_draft" and not self.draft_id:
            raise ValueError("draft_id is required")
        if self.action in ("send", "reply") and (not self.to or not self.body):
            raise ValueError("to and body are required")
        if self.action == "reply" and not self.thread_id:
            raise ValueError("thread_id is required to reply")
        return self


class EmailSendOutput(BaseModel):
    action: str
    sent: bool
    message_id: str | None = None
    thread_id: str | None = None


EMAIL_SEND = ToolDefinition(
    tool_id="email.send",
    name="Send email",
    description="Send or reply to email. Always requires human approval.",
    version="1.0.0",
    permission=ToolPermissionTier.SENSITIVE,
    risk_level=ToolRiskLevel.HIGH,
    idempotency=IdempotencyMode.NONE,
    timeout_seconds=25.0,
    input_model=EmailSendInput,
    output_model=EmailSendOutput,
    rate_limit_per_minute=10,
)


async def execute_email_send(context: ToolContext, arguments: BaseModel) -> ToolResult:
    args = EmailSendInput.model_validate(arguments)
    token = await _token(context)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            client = GoogleGmailClient(http, token)
            if args.action == "send_draft":
                raw = await client.send_draft(args.draft_id or "")
            else:
                raw = await client.send_message(
                    to=args.to or "",
                    subject=args.subject or "",
                    body=args.body or "",
                    thread_id=args.thread_id if args.action == "reply" else None,
                    in_reply_to=args.in_reply_to,
                    references=args.references,
                )
    except Exception as exc:
        raise _tool_error(exc) from exc
    return ToolResult(
        output=EmailSendOutput(
            action=args.action,
            sent=True,
            message_id=raw.get("id"),
            thread_id=raw.get("thread_id"),
        )
    )
