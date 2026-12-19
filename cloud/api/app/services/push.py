"""FCM HTTP v1 transport and the durable push delivery worker.

PostgreSQL is the source of truth: the outbox row, its attempts and its final
state live in `notification_deliveries`. FCM only transports an opaque
notification id; a payload never contains memory, conversation or notification
text. `sent` means FCM accepted the message - never that a user saw it.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

import asyncpg
import httpx
import jwt

from app.config import Settings
from app.contracts import PushTickResponse
from app.db import Database
from app.repositories import notification_deliveries, notification_preferences

logger = logging.getLogger("blitz.push")

_FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_TOKEN_URI = "https://oauth2.googleapis.com/token"
_FCM_HOST = "https://fcm.googleapis.com"


@dataclass(frozen=True)
class FcmResult:
    ok: bool
    permanent: bool = False
    retry_after_seconds: float | None = None
    # Sanitized summary only: never a provider body, token or user content.
    error: str | None = None


class FcmTransport(Protocol):
    enabled: bool

    async def send(self, token: str, data: dict[str, str]) -> FcmResult: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True)
class FcmCredentials:
    project_id: str
    client_email: str
    private_key: str


def load_fcm_credentials(settings: Settings) -> FcmCredentials | None:
    """Parse a service-account JSON string or file path. Never logs content."""
    raw = settings.fcm_service_account_json.strip()
    if not raw:
        return None
    try:
        if raw.startswith("{"):
            data = json.loads(raw)
        else:
            with open(raw, encoding="utf-8") as handle:
                data = json.load(handle)
        project = settings.fcm_project_id or str(data.get("project_id") or "")
        email = str(data.get("client_email") or "")
        key = str(data.get("private_key") or "")
        if not project or not email or not key:
            return None
        return FcmCredentials(project_id=project, client_email=email, private_key=key)
    except Exception:
        logger.warning("FCM credentials could not be parsed")
        return None


def push_data(notification_id: UUID, notification_type: str) -> dict[str, str]:
    """Minimal, opaque metadata. No title, body, memory or conversation text."""
    return {"v": "1", "notification_id": str(notification_id), "type": notification_type}


class DisabledFcmTransport:
    """Local development / tests without Firebase credentials."""

    enabled = False

    async def send(self, token: str, data: dict[str, str]) -> FcmResult:
        return FcmResult(ok=False, error="push is not configured")

    async def aclose(self) -> None:
        return None


class GoogleFcmTransport:
    """FCM HTTP v1 using a service account and the existing PyJWT/httpx deps."""

    enabled = True

    def __init__(
        self,
        credentials: FcmCredentials,
        *,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._credentials = credentials
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._access_token: str | None = None
        self._token_expiry = 0.0
        self._lock = asyncio.Lock()

    async def _token(self) -> str:
        async with self._lock:
            if self._access_token and self._token_expiry > time.time() + 60:
                return self._access_token
            issued_at = int(time.time())
            assertion = jwt.encode(
                {
                    "iss": self._credentials.client_email,
                    "scope": _FCM_SCOPE,
                    "aud": _TOKEN_URI,
                    "iat": issued_at,
                    "exp": issued_at + 3600,
                },
                self._credentials.private_key,
                algorithm="RS256",
            )
            response = await self._client.post(
                _TOKEN_URI,
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
            )
            if response.status_code != 200:
                raise RuntimeError("fcm token exchange failed")
            body = response.json()
            token = str(body.get("access_token") or "")
            if not token:
                raise RuntimeError("fcm token exchange returned no token")
            self._access_token = token
            self._token_expiry = time.time() + int(body.get("expires_in", 3600))
            return token

    async def send(self, token: str, data: dict[str, str]) -> FcmResult:
        try:
            access_token = await self._token()
        except Exception:
            return FcmResult(ok=False, error="fcm authentication failed")
        try:
            response = await self._client.post(
                f"{_FCM_HOST}/v1/projects/{self._credentials.project_id}/messages:send",
                headers={"Authorization": f"Bearer {access_token}"},
                json={
                    "message": {
                        "token": token,
                        "data": data,
                        # Data-only, high priority: the app fetches the
                        # authoritative notification before displaying it.
                        "android": {"priority": "high", "ttl": "3600s"},
                    }
                },
            )
        except httpx.TimeoutException:
            return FcmResult(ok=False, error="fcm timeout")
        except httpx.HTTPError:
            return FcmResult(ok=False, error="fcm network error")
        if response.status_code == 200:
            return FcmResult(ok=True)
        return self._classify(response)

    @staticmethod
    def _classify(response: httpx.Response) -> FcmResult:
        status = ""
        error_code = ""
        try:
            error = response.json().get("error", {})
            status = str(error.get("status") or "")[:40]
            for detail in error.get("details") or []:
                if isinstance(detail, dict) and detail.get("errorCode"):
                    error_code = str(detail["errorCode"])[:60]
        except Exception:
            pass
        permanent_codes = {"UNREGISTERED", "INVALID_ARGUMENT", "SENDER_ID_MISMATCH"}
        if response.status_code == 404 or error_code in permanent_codes:
            return FcmResult(
                ok=False,
                permanent=True,
                error=f"fcm permanent error ({error_code or status or 'unknown'})",
            )
        retry_after = response.headers.get("Retry-After", "")
        retry_seconds = float(retry_after) if retry_after.isdigit() else None
        return FcmResult(
            ok=False,
            retry_after_seconds=retry_seconds,
            error=f"fcm transient error ({status or response.status_code})",
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


def build_fcm_transport(settings: Settings) -> FcmTransport:
    credentials = load_fcm_credentials(settings)
    if credentials is None:
        return DisabledFcmTransport()
    return GoogleFcmTransport(credentials)


class PushService:
    """Enqueue deliveries in the notification transaction; deliver in bounded ticks."""

    def __init__(self, *, db: Database, settings: Settings, transport: FcmTransport) -> None:
        self._db = db
        self._settings = settings
        self._transport = transport

    @property
    def transport(self) -> FcmTransport:
        return self._transport

    async def enqueue(self, conn: asyncpg.Connection, notification) -> int:
        """Create one outbox row per eligible device, respecting preferences."""
        if not await notification_preferences.enabled_for(
            conn, notification.user_id, notification.type
        ):
            return 0
        return await notification_deliveries.enqueue_for_devices(
            conn, notification_id=notification.id, user_id=notification.user_id
        )

    async def tick(self, *, limit: int | None = None) -> PushTickResponse:
        if not self._transport.enabled:
            return PushTickResponse()
        batch = limit or self._settings.push_batch_size
        async with self._db.transaction() as conn:
            await notification_deliveries.recover_expired_leases(conn)
            claims = await notification_deliveries.claim(
                conn, limit=batch, lease_seconds=self._settings.push_lease_seconds
            )
        stats = {"claimed": len(claims), "sent": 0, "retrying": 0, "failed": 0, "skipped": 0}
        for claim in claims:
            await self._deliver(claim, stats)
        return PushTickResponse(**stats)

    async def _deliver(
        self, claim: notification_deliveries.DeliveryClaim, stats: dict[str, int]
    ) -> None:
        try:
            async with self._db.connection() as conn:
                if not await notification_preferences.enabled_for(conn, claim.user_id, claim.type):
                    await notification_deliveries.mark_skipped(
                        conn, claim.id, reason="disabled by user preference"
                    )
                    stats["skipped"] += 1
                    return
                device = await notification_deliveries.device_for(
                    conn, claim.user_id, claim.device_id
                )
                if not device.is_active or not device.token:
                    await notification_deliveries.mark_failed(
                        conn, claim.id, error="device has no active push token"
                    )
                    stats["failed"] += 1
                    return
                result = await self._transport.send(
                    device.token, push_data(claim.notification_id, claim.type)
                )
                if result.ok:
                    await notification_deliveries.mark_sent(conn, claim.id)
                    stats["sent"] += 1
                elif result.permanent:
                    await notification_deliveries.clear_device_token(
                        conn, claim.user_id, claim.device_id
                    )
                    await notification_deliveries.mark_failed(
                        conn, claim.id, error=result.error or "permanent provider error"
                    )
                    stats["failed"] += 1
                elif claim.attempts >= self._settings.push_max_attempts:
                    await notification_deliveries.mark_failed(
                        conn, claim.id, error=result.error or "max attempts reached"
                    )
                    stats["failed"] += 1
                else:
                    delay = min(
                        self._settings.push_backoff_seconds * (2 ** max(0, claim.attempts - 1)),
                        self._settings.push_max_backoff_seconds,
                    )
                    if result.retry_after_seconds:
                        delay = max(delay, result.retry_after_seconds)
                    await notification_deliveries.mark_retry(
                        conn,
                        claim.id,
                        error=result.error or "provider error",
                        next_attempt_at=datetime.now(UTC) + timedelta(seconds=delay),
                    )
                    stats["retrying"] += 1
        except Exception:
            # One bad delivery must not abort the tick or the notification.
            logger.warning("push delivery attempt failed")
            stats["failed"] += 1
            try:
                async with self._db.connection() as conn:
                    await notification_deliveries.mark_retry(
                        conn,
                        claim.id,
                        error="internal delivery error",
                        next_attempt_at=datetime.now(UTC)
                        + timedelta(seconds=self._settings.push_backoff_seconds),
                    )
            except Exception:
                logger.warning("push delivery state could not be recorded")
