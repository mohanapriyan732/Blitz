"""Google Calendar/Gmail REST mapping against a mocked HTTP layer (no real Google)."""

import base64
import json
from datetime import UTC, datetime

import httpx
import pytest

from app.integrations.google import (
    GoogleApiError,
    GoogleCalendarClient,
    GoogleGmailClient,
    attachment_metadata,
)

START = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
END = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


def calendar_client(handler):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GoogleCalendarClient(http, "access-token"), http


def gmail_client(handler):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GoogleGmailClient(http, "access-token"), http


async def test_list_events_maps_items_and_skips_cancelled():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "e1",
                        "summary": "Standup",
                        "start": {"dateTime": "2026-12-20T09:00:00Z"},
                        "end": {"dateTime": "2026-12-20T09:15:00Z"},
                        "status": "confirmed",
                    },
                    {
                        "id": "e2",
                        "summary": "Cancelled",
                        "start": {"dateTime": "2026-12-20T09:00:00Z"},
                        "end": {"dateTime": "2026-12-20T09:15:00Z"},
                        "status": "cancelled",
                    },
                ]
            },
        )

    client, http = calendar_client(handler)
    events = await client.list_events(time_min=START, time_max=END)
    await http.aclose()
    assert [event.id for event in events] == ["e1"]
    assert "singleEvents=true" in captured["url"]
    assert "timeMin=2026-12-20T09" in captured["url"]


async def test_create_event_body_and_timezone():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "id": "new",
                "summary": "Focus",
                "start": {"dateTime": "2026-12-20T09:00:00Z"},
                "end": {"dateTime": "2026-12-20T10:00:00Z"},
            },
        )

    client, http = calendar_client(handler)
    event = await client.create_event(
        calendar_id="primary",
        summary="Focus",
        start=START,
        end=END,
        timezone="Europe/Berlin",
    )
    await http.aclose()
    assert event.id == "new"
    assert captured["body"]["start"]["timeZone"] == "Europe/Berlin"
    assert captured["body"]["summary"] == "Focus"


async def test_update_and_cancel_event():
    methods = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if request.method == "PATCH":
            return httpx.Response(
                200,
                json={
                    "id": "e1",
                    "summary": "Moved",
                    "start": {"dateTime": "2026-12-20T11:00:00Z"},
                    "end": {"dateTime": "2026-12-20T12:00:00Z"},
                },
            )
        return httpx.Response(204)

    client, http = calendar_client(handler)
    updated = await client.update_event(
        calendar_id="primary",
        event_id="e1",
        fields={"summary": "Moved", "start": START, "end": END},
        timezone="UTC",
    )
    cancelled = await client.cancel_event(calendar_id="primary", event_id="e1")
    await http.aclose()
    assert updated.summary == "Moved"
    assert cancelled is True
    assert methods == ["PATCH", "DELETE"]


async def test_availability_maps_busy_slots():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/freeBusy")
        return httpx.Response(
            200,
            json={
                "calendars": {
                    "primary": {
                        "busy": [{"start": "2026-12-20T09:00:00Z", "end": "2026-12-20T10:00:00Z"}]
                    }
                }
            },
        )

    client, http = calendar_client(handler)
    busy = await client.availability(time_min=START, time_max=END, calendar_ids=["primary"])
    await http.aclose()
    assert busy == [
        {
            "calendar_id": "primary",
            "start": "2026-12-20T09:00:00Z",
            "end": "2026-12-20T10:00:00Z",
        }
    ]


@pytest.mark.parametrize(
    "status, retryable, reauth",
    [(401, False, True), (429, True, False), (500, True, False), (404, False, False)],
)
async def test_calendar_error_mapping(status, retryable, reauth):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "provider detail"}})

    client, http = calendar_client(handler)
    with pytest.raises(GoogleApiError) as caught:
        await client.list_events(time_min=START, time_max=END)
    await http.aclose()
    assert caught.value.retryable is retryable
    assert caught.value.reauth is reauth
    assert "access-token" not in str(caught.value)
    assert "provider detail" not in str(caught.value)


async def test_gmail_search_and_metadata_read():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "m1", "threadId": "t1"}]})
        return httpx.Response(
            200,
            json={
                "id": "m1",
                "threadId": "t1",
                "snippet": "hello",
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "Hi"},
                        {"name": "From", "value": "a@example.com"},
                    ],
                    "parts": [
                        {
                            "filename": "report.pdf",
                            "mimeType": "application/pdf",
                            "body": {"attachmentId": "att1", "size": 1234},
                        }
                    ],
                },
            },
        )

    client, http = gmail_client(handler)
    found = await client.search("from:alice", max_results=5)
    message = await client.get_message("m1")
    await http.aclose()
    assert found == [{"id": "m1", "thread_id": "t1"}]
    assert message["subject"] == "Hi"
    assert message["from"] == "a@example.com"
    assert message["attachments"] == [
        {"filename": "report.pdf", "mime_type": "application/pdf", "size": 1234}
    ]
    assert "body" not in message


async def test_gmail_body_is_decoded_only_when_requested():
    encoded = base64.urlsafe_b64encode(b"Full body text").decode().rstrip("=")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "m1",
                "threadId": "t1",
                "payload": {"headers": [], "body": {"data": encoded}},
            },
        )

    client, http = gmail_client(handler)
    message = await client.get_message("m1", include_body=True)
    await http.aclose()
    assert message["body"] == "Full body text"


async def test_gmail_thread_returns_messages():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/threads/t1" in str(request.url)
        return httpx.Response(
            200,
            json={
                "messages": [
                    {"id": "m1", "threadId": "t1", "payload": {"headers": []}},
                    {"id": "m2", "threadId": "t1", "payload": {"headers": []}},
                ]
            },
        )

    client, http = gmail_client(handler)
    thread = await client.get_thread("t1")
    await http.aclose()
    assert [message["id"] for message in thread] == ["m1", "m2"]


async def test_gmail_draft_raw_mime_and_update():
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"id": "d1", "message": {"id": "m1"}})

    client, http = gmail_client(handler)
    created = await client.create_draft(to="b@example.com", subject="Hello", body="World")
    updated = await client.update_draft("d1", to="b@example.com", subject="Hello", body="Again")
    await http.aclose()
    assert created == {"id": "d1", "message_id": "m1"}
    assert updated["id"] == "d1"
    assert captured[0].method == "POST"
    assert captured[1].method == "PUT"
    raw = json.loads(captured[0].content)["message"]["raw"]
    decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
    assert "To: b@example.com" in decoded
    assert "Subject: Hello" in decoded
    assert "World" in decoded


async def test_gmail_send_draft_and_reply_headers():
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"id": "m9", "threadId": "t9"})

    client, http = gmail_client(handler)
    draft = await client.send_draft("d1")
    reply = await client.send_message(
        to="b@example.com",
        subject="Re: Hello",
        body="Thanks",
        thread_id="t9",
        in_reply_to="<m1@example.com>",
        references="<m1@example.com>",
    )
    await http.aclose()
    assert draft == {"id": "m9", "thread_id": "t9"}
    assert reply["thread_id"] == "t9"
    sent = json.loads(captured[1].content)
    assert sent["threadId"] == "t9"
    decoded = base64.urlsafe_b64decode(sent["raw"] + "=" * (-len(sent["raw"]) % 4)).decode()
    assert "In-Reply-To: <m1@example.com>" in decoded


def test_attachment_metadata_never_returns_content():
    payload = {
        "filename": "a.pdf",
        "mimeType": "application/pdf",
        "body": {"attachmentId": "x", "size": 10, "data": "c2VjcmV0"},
    }
    assert attachment_metadata(payload) == [
        {"filename": "a.pdf", "mime_type": "application/pdf", "size": 10}
    ]
