"""Account deletion gateway (Supabase Auth admin API).

The service-role key is server-only and never reaches Android. Deleting the
auth user cascades every app table through their auth.users foreign keys.
"""

import logging
from typing import Protocol
from uuid import UUID

import httpx

from app.config import Settings

logger = logging.getLogger("blitz.privacy")


class AccountDeletionError(RuntimeError):
    """Sanitized failure; never contains provider bodies or credentials."""


class AccountDeletionGateway(Protocol):
    async def delete_user(self, user_id: UUID) -> None: ...


class SupabaseAdminAccountDeleter:
    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self._url = settings.supabase_url.rstrip("/")
        self._key = settings.supabase_service_role_key
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)

    @property
    def configured(self) -> bool:
        return bool(self._url and self._key)

    async def delete_user(self, user_id: UUID) -> None:
        if not self.configured:
            raise AccountDeletionError("Account deletion is not configured")
        try:
            response = await self._client.delete(
                f"{self._url}/auth/v1/admin/users/{user_id}",
                headers={
                    "apikey": self._key,
                    "Authorization": f"Bearer {self._key}",
                },
            )
        except httpx.HTTPError as exc:
            raise AccountDeletionError("Account deletion service is unreachable") from exc
        # 404: already deleted, which is the desired end state.
        if response.status_code not in (200, 204, 404):
            raise AccountDeletionError("Account deletion failed")

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
