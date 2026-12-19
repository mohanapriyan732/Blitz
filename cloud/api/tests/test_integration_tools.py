"""Calendar/email tool policy and mapping with fake Google clients."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.integrations.google import CalendarEvent
from app.integrations.oauth import IntegrationNotConnected
from app.integrations.service import IntegrationService
from app.tools.base import (
    ToolContext,
    ToolExecutionFailure,
    ToolPermissionTier,
)
from app.tools.catalog import build_default_registry
from app.tools.implementations import integrations as tools

START = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
END = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


class FakeCalendar:
    def __init__(self) -> None:
        self.events: list[CalendarEvent] = []
        self.created: list[dict] = []
        self.updated: list[dict] = []
        self.cancelled: list[dict] = []

    async def list_events(self, **kwargs):
        return self.events

    async def availability(self, **kwargs):
        return [{"calendar_id": "primary", "start": "s", "end": "e"}]

    async def create_event(self, **kwargs):
        self.created.append(kwargs)
        return CalendarEvent(
            id="new",
            summary=kwargs["summary"],
            start=kwargs["start"].isoformat(),
            end=kwargs["end"].isoformat(),
        )

    async def update_event(self, **kwargs):
        self.updated.append(kwargs)
        return CalendarEvent(id=kwargs["event_id"], summary="updated", start="s", end="e")

    async def cancel_event(self, **kwargs):
        self.cancelled.append(kwargs)
        return True


class FakeGmail:
    def __init__(self) -> None:
        self.searched: list[tuple[str, int]] = []
        self.drafts: list[dict] = []
        self.sent: list[dict] = []

    async def search(self, query, *, max_results=10):
        self.searched.append((query, max_results))
        return [{"id": "m1", "thread_id": "t1"}]

    async def get_message(self, message_id, *, include_body=False):
        return {
            "id": message_id,
            "thread_id": "t1",
            "subject": "Hi",
            "from": "a@example.com",
            "attachments": [],
            "body": "body text" if include_body else None,
        }

    async def get_thread(self, thread_id, *, include_body=False):
        return [
            {"id": "m1", "thread_id": thread_id, "attachments": []},
            {"id": "m2", "thread_id": thread_id, "attachments": []},
        ]

    async def create_draft(self, **kwargs):
        self.drafts.append(kwargs)
        return {"id": "d1", "message_id": "m1"}

    async def update_draft(self, draft_id, **kwargs):
        return {"id": draft_id, "message_id": "m2"}

    async def send_draft(self, draft_id):
        return {"id": "m9", "thread_id": "t9"}

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return {"id": "m10", "thread_id": kwargs.get("thread_id") or "t10"}


@pytest.fixture
def google(monkeypatch):
    calendar = FakeCalendar()
    gmail = FakeGmail()
    monkeypatch.setattr(tools, "GoogleCalendarClient", lambda http, token: calendar)
    monkeypatch.setattr(tools, "GoogleGmailClient", lambda http, token: gmail)

    async def access_token(self, user_id):
        return "access-token"

    monkeypatch.setattr(IntegrationService, "access_token", access_token)
    return calendar, gmail


@pytest.fixture
def context(db, users, api_settings):
    return ToolContext(user_id=users["alice"], db=db, settings=api_settings)


def test_permission_tiers_are_enforced_by_definitions():
    registry = build_default_registry()
    assert registry.resolve("calendar.events").definition.permission is ToolPermissionTier.READ_ONLY
    assert (
        registry.resolve("calendar.create").definition.permission is ToolPermissionTier.REVERSIBLE
    )
    assert registry.resolve("calendar.cancel").definition.permission is ToolPermissionTier.SENSITIVE
    assert registry.resolve("email.send").definition.permission is ToolPermissionTier.SENSITIVE
    assert registry.resolve("email.draft").definition.permission is ToolPermissionTier.REVERSIBLE
    assert registry.resolve("calendar.cancel").definition.effective_requires_approval
    assert registry.resolve("email.send").definition.effective_requires_approval
    assert not registry.resolve("email.search").definition.effective_requires_approval


async def test_calendar_events_and_availability(context, google):
    calendar, _ = google
    calendar.events = [
        CalendarEvent(
            id="e1",
            summary="Standup",
            start="2026-12-20T09:00:00Z",
            end="2026-12-20T09:15:00Z",
        )
    ]
    events = await tools.execute_calendar_events(
        context, tools.CalendarEventsInput(time_min=START, time_max=END)
    )
    assert events.output.count == 1 and events.output.items[0].id == "e1"

    availability = await tools.execute_calendar_availability(
        context, tools.CalendarAvailabilityInput(time_min=START, time_max=END)
    )
    assert availability.output.count == 1


async def test_calendar_create_reports_conflicts_instead_of_double_booking(context, google):
    calendar, _ = google
    calendar.events = [
        CalendarEvent(
            id="busy",
            summary="Busy",
            start="2026-12-20T09:30:00Z",
            end="2026-12-20T09:45:00Z",
        )
    ]
    args = tools.CalendarCreateInput(summary="Focus", start=START, end=END, timezone="UTC")
    blocked = await tools.execute_calendar_create(context, args)
    assert blocked.output.created is False
    assert blocked.output.conflicts[0].id == "busy"
    assert calendar.created == []

    allowed = await tools.execute_calendar_create(
        context,
        tools.CalendarCreateInput(
            summary="Focus", start=START, end=END, timezone="UTC", allow_conflict=True
        ),
    )
    assert allowed.output.created is True
    assert len(calendar.created) == 1


async def test_calendar_update_excludes_the_event_itself(context, google):
    calendar, _ = google
    calendar.events = [
        CalendarEvent(
            id="self",
            summary="Self",
            start="2026-12-20T09:00:00Z",
            end="2026-12-20T10:00:00Z",
        )
    ]
    result = await tools.execute_calendar_update(
        context,
        tools.CalendarUpdateInput(event_id="self", start=START, end=END, timezone="UTC"),
    )
    assert result.output.updated is True
    assert result.output.conflicts == []


async def test_calendar_cancel(context, google):
    _, _ = google
    result = await tools.execute_calendar_cancel(context, tools.CalendarCancelInput(event_id="e1"))
    assert result.output.cancelled is True


async def test_calendar_invalid_range_fails_clearly(context, google):
    with pytest.raises(ToolExecutionFailure) as caught:
        await tools.execute_calendar_events(
            context, tools.CalendarEventsInput(time_min=END, time_max=START)
        )
    assert caught.value.category.value == "permanent"


async def test_email_search_read_and_thread(context, google):
    _, gmail = google
    found = await tools.execute_email_search(context, tools.EmailSearchInput(query="from:alice"))
    assert found.output.messages[0].id == "m1"
    assert gmail.searched == [("from:alice", 10)]

    message = await tools.execute_email_read(
        context, tools.EmailReadInput(message_id="m1", include_body=True)
    )
    assert message.output.messages[0].body == "body text"

    thread = await tools.execute_email_read(context, tools.EmailReadInput(thread_id="t1"))
    assert thread.output.count == 2


async def test_email_read_requires_exactly_one_target(context, google):
    with pytest.raises(ValidationError):
        await tools.execute_email_read(
            context, tools.EmailReadInput(message_id="m1", thread_id="t1")
        )
    with pytest.raises(ValidationError):
        await tools.execute_email_read(context, tools.EmailReadInput())


async def test_email_draft_and_send(context, google):
    _, gmail = google
    draft = await tools.execute_email_draft(
        context,
        tools.EmailDraftInput(action="create", to="b@example.com", subject="Hi", body="Hello"),
    )
    assert draft.output.draft_id == "d1"
    assert gmail.drafts[0]["to"] == "b@example.com"

    sent = await tools.execute_email_send(
        context, tools.EmailSendInput(action="send_draft", draft_id="d1")
    )
    assert sent.output.sent is True and sent.output.thread_id == "t9"

    reply = await tools.execute_email_send(
        context,
        tools.EmailSendInput(action="reply", to="b@example.com", body="Thanks", thread_id="t9"),
    )
    assert reply.output.thread_id == "t9"
    assert gmail.sent[0]["thread_id"] == "t9"


async def test_email_send_requires_fields_for_action(context, google):
    with pytest.raises(ValidationError):
        tools.EmailSendInput(action="send", to="b@example.com", body=None)
    with pytest.raises(ValidationError):
        tools.EmailSendInput(action="reply", to="b@example.com", body="hi")


async def test_not_connected_is_a_permanent_tool_failure(context, google, monkeypatch):
    async def not_connected(self, user_id):
        raise IntegrationNotConnected()

    monkeypatch.setattr(IntegrationService, "access_token", not_connected)
    with pytest.raises(ToolExecutionFailure) as caught:
        await tools.execute_email_search(context, tools.EmailSearchInput(query="x"))
    assert caught.value.category.value == "permanent"
    assert "Connect your Google account" in caught.value.safe_message
