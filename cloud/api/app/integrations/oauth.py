"""OAuth provider abstraction (Google today, others without rewrites later)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from urllib.parse import urlencode

import httpx

from app.config import Settings


class IntegrationProviderError(RuntimeError):
    """Sanitized provider failure. Never carries tokens or response bodies."""

    def __init__(self, message: str, *, retryable: bool = False, reauth: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.reauth = reauth


class IntegrationNotConnected(IntegrationProviderError):
    def __init__(self) -> None:
        super().__init__("No connected account for this integration", reauth=True)


@dataclass(frozen=True)
class OAuthTokens:
    access_token: str
    refresh_token: str | None
    expires_at: datetime | None
    scopes: list[str]
    token_type: str = "Bearer"


@dataclass(frozen=True)
class OAuthAccount:
    subject: str
    email: str | None


class OAuthProvider(Protocol):
    name: str

    async def authorization_url(
        self, *, state: str, redirect_uri: str, scopes: list[str]
    ) -> str: ...

    async def exchange_code(self, *, code: str, redirect_uri: str) -> OAuthTokens: ...

    async def refresh(self, refresh_token: str) -> OAuthTokens: ...

    async def revoke(self, token: str) -> None: ...

    async def account(self, access_token: str) -> OAuthAccount: ...


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

# Least privilege: read calendars, write events, read/compose/send mail.
GOOGLE_SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
]


class GoogleOAuthProvider:
    name = "google"

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._client_id = settings.google_oauth_client_id
        self._client_secret = settings.google_oauth_client_secret
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)

    @property
    def configured(self) -> bool:
        return bool(self._client_id and self._client_secret)

    async def authorization_url(self, *, state: str, redirect_uri: str, scopes: list[str]) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
            "state": state,
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, *, code: str, redirect_uri: str) -> OAuthTokens:
        return await self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            }
        )

    async def refresh(self, refresh_token: str) -> OAuthTokens:
        return await self._token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            }
        )

    async def _token(self, form: dict[str, str]) -> OAuthTokens:
        try:
            response = await self._client.post(GOOGLE_TOKEN_URL, data=form)
        except httpx.HTTPError as exc:
            raise IntegrationProviderError(
                "Google authorization service is unreachable", retryable=True
            ) from exc
        if response.status_code >= 400:
            reauth = response.status_code in (400, 401)
            raise IntegrationProviderError("Google authorization failed", reauth=reauth)
        try:
            body = response.json()
            access = str(body["access_token"])
        except Exception as exc:
            raise IntegrationProviderError(
                "Google returned an invalid authorization response"
            ) from exc
        expires_in = body.get("expires_in")
        from datetime import UTC, datetime, timedelta

        expires_at = datetime.now(UTC) + timedelta(seconds=int(expires_in)) if expires_in else None
        scope = str(body.get("scope") or "")
        return OAuthTokens(
            access_token=access,
            refresh_token=body.get("refresh_token"),
            expires_at=expires_at,
            scopes=[part for part in scope.split() if part],
            token_type=str(body.get("token_type") or "Bearer"),
        )

    async def revoke(self, token: str) -> None:
        try:
            await self._client.post(GOOGLE_REVOKE_URL, data={"token": token})
        except httpx.HTTPError:
            # Revocation is best effort; local credentials are deleted anyway.
            return

    async def account(self, access_token: str) -> OAuthAccount:
        try:
            response = await self._client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
        except httpx.HTTPError as exc:
            raise IntegrationProviderError(
                "Google account lookup is unreachable", retryable=True
            ) from exc
        if response.status_code >= 400:
            raise IntegrationProviderError("Google account lookup failed", reauth=True)
        body = response.json()
        subject = str(body.get("sub") or "")
        if not subject:
            raise IntegrationProviderError("Google account lookup returned no subject")
        return OAuthAccount(subject=subject, email=body.get("email"))

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
