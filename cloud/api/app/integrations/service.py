"""Google integration lifecycle: OAuth state, encrypted tokens, refresh, revoke.

Ownership always comes from the JWT (or, for the browser callback, from the
single-use hashed state row created under an authenticated request).
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.config import Settings
from app.contracts import IntegrationAuthorizeResponse, IntegrationResponse
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.integrations.crypto import IntegrationUnavailable, TokenCipher
from app.integrations.oauth import (
    GOOGLE_SCOPES,
    GoogleOAuthProvider,
    IntegrationNotConnected,
    IntegrationProviderError,
    OAuthProvider,
)
from app.repositories import integrations

PROVIDER = "google"


def integration_api_error(exc: IntegrationProviderError) -> ApiError:
    if exc.reauth:
        return ApiError(
            409,
            ErrorCode.CONFLICT,
            "Google access expired. Reconnect your account in Integrations.",
        )
    if exc.retryable:
        return ApiError(503, ErrorCode.PROVIDER_UNAVAILABLE, "Google is temporarily unavailable.")
    return ApiError(502, ErrorCode.PROVIDER_INVALID_RESPONSE, "Google request failed.")


class IntegrationService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        provider: OAuthProvider | None = None,
        cipher: TokenCipher | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._provider = provider
        self._cipher = cipher
        if (
            self._provider is None
            and settings.google_oauth_client_id
            and settings.google_oauth_client_secret
        ):
            self._provider = GoogleOAuthProvider(settings)
        if self._cipher is None and settings.integration_token_key:
            try:
                self._cipher = TokenCipher(settings.integration_token_key)
            except IntegrationUnavailable:
                self._cipher = None

    def _require(self) -> tuple[OAuthProvider, TokenCipher]:
        if self._provider is None or self._cipher is None:
            raise ApiError(
                503,
                ErrorCode.SERVICE_UNAVAILABLE,
                "Google integration is not configured on this server.",
            )
        if not self._settings.google_oauth_redirect_uri:
            raise ApiError(
                503,
                ErrorCode.SERVICE_UNAVAILABLE,
                "Google OAuth redirect URI is not configured.",
            )
        return self._provider, self._cipher

    def _response(self, record: integrations.IntegrationRecord) -> IntegrationResponse:
        return IntegrationResponse(
            id=record.id,
            provider=record.provider,
            external_email=record.external_email,
            scopes=record.scopes,
            status=record.status,
            connected_at=record.created_at,
            updated_at=record.updated_at,
        )

    async def list(self, user_id: UUID) -> list[IntegrationResponse]:
        async with self._db.connection() as conn:
            records = await integrations.list_for_user(conn, user_id)
        return [self._response(record) for record in records]

    async def authorize(self, user_id: UUID) -> IntegrationAuthorizeResponse:
        provider, _ = self._require()
        state = secrets.token_urlsafe(32)
        state_hash = hashlib.sha256(state.encode()).hexdigest()
        expires_at = datetime.now(UTC) + timedelta(
            seconds=self._settings.integration_oauth_state_ttl_seconds
        )
        url = await provider.authorization_url(
            state=state,
            redirect_uri=self._settings.google_oauth_redirect_uri,
            scopes=GOOGLE_SCOPES,
        )
        async with self._db.connection() as conn:
            await integrations.delete_expired_states(conn)
            await integrations.create_state(
                conn,
                state_hash=state_hash,
                user_id=user_id,
                provider=PROVIDER,
                scopes=" ".join(GOOGLE_SCOPES),
                expires_at=expires_at,
            )
        return IntegrationAuthorizeResponse(authorization_url=url, expires_at=expires_at)

    async def complete(
        self, *, state: str, code: str | None, error: str | None
    ) -> IntegrationResponse:
        provider, cipher = self._require()
        state_hash = hashlib.sha256(state.encode()).hexdigest()
        async with self._db.transaction() as conn:
            row = await integrations.consume_state(conn, state_hash)
        if row is None:
            raise ApiError(
                400, ErrorCode.VALIDATION_ERROR, "Invalid or expired authorization state."
            )
        if error:
            raise ApiError(400, ErrorCode.VALIDATION_ERROR, "Authorization was denied.")
        if not code:
            raise ApiError(400, ErrorCode.VALIDATION_ERROR, "Authorization code is missing.")

        user_id: UUID = row["user_id"]
        try:
            tokens = await provider.exchange_code(
                code=code, redirect_uri=self._settings.google_oauth_redirect_uri
            )
            account = await provider.account(tokens.access_token)
        except IntegrationProviderError as exc:
            raise integration_api_error(exc) from exc

        async with self._db.transaction() as conn:
            record = await integrations.upsert(
                conn,
                user_id,
                provider=PROVIDER,
                external_account_id=account.subject,
                external_email=account.email,
                scopes=tokens.scopes or GOOGLE_SCOPES,
            )
            await integrations.save_credentials(
                conn,
                user_id,
                record.id,
                access_token_enc=cipher.encrypt(tokens.access_token),
                refresh_token_enc=(
                    cipher.encrypt(tokens.refresh_token) if tokens.refresh_token else None
                ),
                token_expires_at=tokens.expires_at,
                scopes=" ".join(tokens.scopes),
                token_type=tokens.token_type,
            )
        return self._response(record)

    async def access_token(self, user_id: UUID) -> str:
        """Valid access token for the user's Google account, refreshed if needed.

        The provider refresh happens outside any database transaction so a slow
        Google call can never hold a connection or row locks.
        """
        provider, cipher = self._require()
        async with self._db.connection() as conn:
            integration = await integrations.get_active_by_provider(conn, user_id, PROVIDER)
            if integration is None:
                raise IntegrationNotConnected()
            credentials = await integrations.get_credentials(conn, user_id, integration.id)
            if credentials is None:
                raise IntegrationNotConnected()
            access_token = cipher.decrypt(credentials.access_token_enc)
            expiring = credentials.token_expires_at is None or (
                credentials.token_expires_at <= datetime.now(UTC) + timedelta(seconds=60)
            )
            if not expiring:
                return access_token
            if credentials.refresh_token_enc is None:
                raise IntegrationNotConnected()
            refresh_token = cipher.decrypt(credentials.refresh_token_enc)

        try:
            refreshed = await provider.refresh(refresh_token)
        except IntegrationProviderError:
            async with self._db.connection() as conn:
                await integrations.set_status(conn, user_id, integration.id, "error")
            raise

        async with self._db.transaction() as conn:
            current = await integrations.get_credentials(conn, user_id, integration.id)
            if current is not None and current.access_token_enc != credentials.access_token_enc:
                # Another request refreshed first; use its token.
                return cipher.decrypt(current.access_token_enc)
            await integrations.save_credentials(
                conn,
                user_id,
                integration.id,
                access_token_enc=cipher.encrypt(refreshed.access_token),
                refresh_token_enc=(
                    cipher.encrypt(refreshed.refresh_token) if refreshed.refresh_token else None
                ),
                token_expires_at=refreshed.expires_at,
                scopes=" ".join(refreshed.scopes),
                token_type=refreshed.token_type,
            )
        return refreshed.access_token

    async def disconnect(self, user_id: UUID, integration_id: UUID) -> None:
        provider, cipher = self._require()
        revoked_token: str | None = None
        async with self._db.transaction() as conn:
            record = await integrations.get(conn, user_id, integration_id)
            if record is None:
                raise not_found("Integration")
            credentials = await integrations.get_credentials(conn, user_id, integration_id)
            if credentials is not None:
                try:
                    revoked_token = cipher.decrypt(
                        credentials.refresh_token_enc or credentials.access_token_enc
                    )
                except Exception:
                    revoked_token = None
                await integrations.delete_credentials(conn, user_id, integration_id)
            await integrations.set_status(conn, user_id, integration_id, "revoked")
        if revoked_token:
            # Best effort: local credentials are gone regardless.
            await provider.revoke(revoked_token)

    async def aclose(self) -> None:
        close = getattr(self._provider, "aclose", None)
        if close is not None:
            await close()
