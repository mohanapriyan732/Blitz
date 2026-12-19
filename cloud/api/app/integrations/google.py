"""Google Calendar and Gmail REST clients over httpx.

No Google SDK is required. Every client is bound to one user's access token;
ownership is resolved before it is constructed. Provider errors are normalized
and sanitized (never echo tokens or raw provider bodies).
"""

import base64
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

import httpx

CALENDAR_BASE = "https://www.googleapis.com/calendar/v3"
GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"


class GoogleApiError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, reauth: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.reauth = reauth


def _raise_for(response: httpx.Response, provider: str) -> None:
    if response.status_code < 400:
        return
    raise GoogleApiError(
        f"{provider} request failed ({response.status_code})",
        retryable=response.status_code == 429 or response.status_code >= 500,
        reauth=response.status_code == 401,
    )


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


@dataclass(frozen=True)
class CalendarEvent:
    id: str
    summary: str
    start: str
    end: str
    location: str | None = None
    status: str = "confirmed"


def _event(raw: dict[str, Any]) -> CalendarEvent:
    start = raw.get("start", {})
    end = raw.get("end", {})
    return CalendarEvent(
        id=str(raw.get("id", "")),
        summary=str(raw.get("summary", "")),
        start=str(start.get("dateTime") or start.get("date") or ""),
        end=str(end.get("dateTime") or end.get("date") or ""),
        location=raw.get("location"),
        status=str(raw.get("status", "confirmed")),
    )


class GoogleCalendarClient:
    def __init__(self, http: httpx.AsyncClient, access_token: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def list_calendars(self) -> list[dict[str, Any]]:
        response = await self._http.get(
            f"{CALENDAR_BASE}/users/me/calendarList",
            headers=self._headers,
            params={"maxResults": 50},
        )
        _raise_for(response, "Calendar")
        return [
            {
                "id": item.get("id"),
                "summary": item.get("summary"),
                "primary": bool(item.get("primary")),
                "timezone": item.get("timeZone"),
            }
            for item in response.json().get("items", [])
        ]

    async def list_events(
        self,
        *,
        calendar_id: str = "primary",
        time_min: datetime,
        time_max: datetime,
        max_results: int = 20,
    ) -> list[CalendarEvent]:
        response = await self._http.get(
            f"{CALENDAR_BASE}/calendars/{calendar_id}/events",
            headers=self._headers,
            params={
                "timeMin": _iso(time_min),
                "timeMax": _iso(time_max),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": max_results,
            },
        )
        _raise_for(response, "Calendar")
        return [
            _event(item)
            for item in response.json().get("items", [])
            if item.get("status") != "cancelled"
        ]

    async def availability(
        self, *, time_min: datetime, time_max: datetime, calendar_ids: list[str]
    ) -> list[dict[str, Any]]:
        response = await self._http.post(
            f"{CALENDAR_BASE}/freeBusy",
            headers=self._headers,
            json={
                "timeMin": _iso(time_min),
                "timeMax": _iso(time_max),
                "items": [{"id": calendar_id} for calendar_id in calendar_ids],
            },
        )
        _raise_for(response, "Calendar")
        calendars = response.json().get("calendars", {})
        busy: list[dict[str, Any]] = []
        for calendar_id, payload in calendars.items():
            for slot in payload.get("busy", []):
                busy.append(
                    {"calendar_id": calendar_id, "start": slot.get("start"), "end": slot.get("end")}
                )
        return sorted(busy, key=lambda item: item["start"])

    async def create_event(
        self,
        *,
        calendar_id: str,
        summary: str,
        start: datetime,
        end: datetime,
        timezone: str,
        description: str | None = None,
        location: str | None = None,
    ) -> CalendarEvent:
        response = await self._http.post(
            f"{CALENDAR_BASE}/calendars/{calendar_id}/events",
            headers=self._headers,
            json={
                "summary": summary,
                "start": {"dateTime": _iso(start), "timeZone": timezone},
                "end": {"dateTime": _iso(end), "timeZone": timezone},
                "description": description,
                "location": location,
            },
        )
        _raise_for(response, "Calendar")
        return _event(response.json())

    async def update_event(
        self,
        *,
        calendar_id: str,
        event_id: str,
        fields: dict[str, Any],
        timezone: str | None = None,
    ) -> CalendarEvent:
        body: dict[str, Any] = {}
        if "summary" in fields:
            body["summary"] = fields["summary"]
        if "description" in fields:
            body["description"] = fields["description"]
        if "location" in fields:
            body["location"] = fields["location"]
        if "start" in fields:
            body["start"] = {"dateTime": _iso(fields["start"]), "timeZone": timezone}
        if "end" in fields:
            body["end"] = {"dateTime": _iso(fields["end"]), "timeZone": timezone}
        response = await self._http.patch(
            f"{CALENDAR_BASE}/calendars/{calendar_id}/events/{event_id}",
            headers=self._headers,
            json=body,
        )
        _raise_for(response, "Calendar")
        return _event(response.json())

    async def cancel_event(self, *, calendar_id: str, event_id: str) -> bool:
        response = await self._http.delete(
            f"{CALENDAR_BASE}/calendars/{calendar_id}/events/{event_id}",
            headers=self._headers,
        )
        _raise_for(response, "Calendar")
        return True


def _raw_message(
    *,
    to: str | None,
    subject: str | None,
    body: str | None,
    thread_headers: dict[str, str] | None = None,
) -> str:
    message = EmailMessage()
    message.set_content(body or "")
    if to:
        message["To"] = to
    if subject:
        message["Subject"] = subject
    for key, value in (thread_headers or {}).items():
        if value:
            message[key] = value
    return base64.urlsafe_b64encode(message.as_bytes()).decode()


def attachment_metadata(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Only safe metadata: name, mime type and size. Never attachment content."""
    found: list[dict[str, Any]] = []

    def walk(part: dict[str, Any]) -> None:
        body = part.get("body", {})
        if part.get("filename") and body.get("attachmentId"):
            found.append(
                {
                    "filename": part["filename"],
                    "mime_type": part.get("mimeType"),
                    "size": body.get("size"),
                }
            )
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    return found


def _header(headers: list[dict[str, str]], name: str) -> str | None:
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value")
    return None


def _decode_body(payload: dict[str, Any]) -> str:
    data = payload.get("body", {}).get("data")
    if not data:
        for part in payload.get("parts", []) or []:
            if part.get("mimeType") == "text/plain":
                return _decode_body(part)
        return ""
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(errors="replace")
    except Exception:
        return ""


def _message(raw: dict[str, Any], *, include_body: bool) -> dict[str, Any]:
    payload = raw.get("payload", {})
    headers = payload.get("headers", [])
    result = {
        "id": raw.get("id"),
        "thread_id": raw.get("threadId"),
        "subject": _header(headers, "Subject"),
        "from": _header(headers, "From"),
        "to": _header(headers, "To"),
        "date": _header(headers, "Date"),
        "snippet": raw.get("snippet"),
        "attachments": attachment_metadata(payload),
    }
    if include_body:
        result["body"] = _decode_body(payload)[:20_000]
    return result


class GoogleGmailClient:
    def __init__(self, http: httpx.AsyncClient, access_token: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def search(self, query: str, *, max_results: int = 10) -> list[dict[str, str]]:
        response = await self._http.get(
            f"{GMAIL_BASE}/messages",
            headers=self._headers,
            params={"q": query, "maxResults": max_results},
        )
        _raise_for(response, "Gmail")
        return [
            {"id": item["id"], "thread_id": item.get("threadId")}
            for item in response.json().get("messages", [])
        ]

    async def get_message(self, message_id: str, *, include_body: bool = False) -> dict[str, Any]:
        response = await self._http.get(
            f"{GMAIL_BASE}/messages/{message_id}",
            headers=self._headers,
            params={"format": "full" if include_body else "metadata"},
        )
        _raise_for(response, "Gmail")
        return _message(response.json(), include_body=include_body)

    async def get_thread(
        self, thread_id: str, *, include_body: bool = False
    ) -> list[dict[str, Any]]:
        response = await self._http.get(
            f"{GMAIL_BASE}/threads/{thread_id}",
            headers=self._headers,
            params={"format": "full" if include_body else "metadata"},
        )
        _raise_for(response, "Gmail")
        return [
            _message(item, include_body=include_body)
            for item in response.json().get("messages", [])
        ]

    async def create_draft(
        self,
        *,
        to: str | None,
        subject: str | None,
        body: str | None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        message: dict[str, Any] = {"raw": _raw_message(to=to, subject=subject, body=body)}
        if thread_id:
            message["threadId"] = thread_id
        response = await self._http.post(
            f"{GMAIL_BASE}/drafts", headers=self._headers, json={"message": message}
        )
        _raise_for(response, "Gmail")
        raw = response.json()
        return {"id": raw.get("id"), "message_id": raw.get("message", {}).get("id")}

    async def update_draft(
        self,
        draft_id: str,
        *,
        to: str | None,
        subject: str | None,
        body: str | None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        message: dict[str, Any] = {"raw": _raw_message(to=to, subject=subject, body=body)}
        if thread_id:
            message["threadId"] = thread_id
        response = await self._http.put(
            f"{GMAIL_BASE}/drafts/{draft_id}",
            headers=self._headers,
            json={"id": draft_id, "message": message},
        )
        _raise_for(response, "Gmail")
        raw = response.json()
        return {"id": raw.get("id"), "message_id": raw.get("message", {}).get("id")}

    async def send_draft(self, draft_id: str) -> dict[str, Any]:
        response = await self._http.post(
            f"{GMAIL_BASE}/drafts/send", headers=self._headers, json={"id": draft_id}
        )
        _raise_for(response, "Gmail")
        raw = response.json()
        return {"id": raw.get("id"), "thread_id": raw.get("threadId")}

    async def send_message(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
    ) -> dict[str, Any]:
        raw = _raw_message(
            to=to,
            subject=subject,
            body=body,
            thread_headers={"In-Reply-To": in_reply_to, "References": references}
            if thread_id
            else None,
        )
        message: dict[str, Any] = {"raw": raw}
        if thread_id:
            message["threadId"] = thread_id
        response = await self._http.post(
            f"{GMAIL_BASE}/messages/send", headers=self._headers, json=message
        )
        _raise_for(response, "Gmail")
        raw_body = response.json()
        return {"id": raw_body.get("id"), "thread_id": raw_body.get("threadId")}
