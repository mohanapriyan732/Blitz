"""Integration repository. Every query is scoped by the JWT-derived user id."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class IntegrationRecord:
    id: UUID
    user_id: UUID
    provider: str
    external_account_id: str | None
    external_email: str | None
    scopes: list[str]
    status: str
    metadata: dict
    last_synced_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CredentialRecord:
    integration_id: UUID
    user_id: UUID
    access_token_enc: bytes
    refresh_token_enc: bytes | None
    token_expires_at: datetime | None
    scopes: str | None
    token_type: str


_COLUMNS = (
    "id, user_id, provider, external_account_id, external_email, scopes, status, "
    "metadata, last_synced_at, created_at, updated_at"
)


def _record(row: asyncpg.Record) -> IntegrationRecord:
    return IntegrationRecord(
        id=row["id"],
        user_id=row["user_id"],
        provider=row["provider"],
        external_account_id=row["external_account_id"],
        external_email=row["external_email"],
        scopes=list(row["scopes"] or []),
        status=row["status"],
        metadata=row["metadata"],
        last_synced_at=row["last_synced_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def list_for_user(conn: asyncpg.Connection, user_id: UUID) -> list[IntegrationRecord]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS} from public.integrations
         where user_id = $1 and status <> 'revoked'
         order by created_at asc
         limit 10
        """,
        user_id,
    )
    return [_record(row) for row in rows]


async def get(
    conn: asyncpg.Connection, user_id: UUID, integration_id: UUID
) -> IntegrationRecord | None:
    row = await conn.fetchrow(
        f"select {_COLUMNS} from public.integrations where id = $1 and user_id = $2",
        integration_id,
        user_id,
    )
    return _record(row) if row else None


async def get_active_by_provider(
    conn: asyncpg.Connection, user_id: UUID, provider: str
) -> IntegrationRecord | None:
    row = await conn.fetchrow(
        f"""
        select {_COLUMNS} from public.integrations
         where user_id = $1 and provider = $2 and status = 'active'
        """,
        user_id,
        provider,
    )
    return _record(row) if row else None


async def upsert(
    conn: asyncpg.Connection,
    user_id: UUID,
    *,
    provider: str,
    external_account_id: str | None,
    external_email: str | None,
    scopes: list[str],
) -> IntegrationRecord:
    """Reconnecting the same provider replaces the account in place."""
    row = await conn.fetchrow(
        f"""
        insert into public.integrations
            (user_id, provider, external_account_id, external_email, scopes,
             status, last_synced_at)
        values ($1, $2, $3, $4, $5, 'active', now())
        on conflict (user_id, provider) do update set
            external_account_id = excluded.external_account_id,
            external_email = excluded.external_email,
            scopes = excluded.scopes,
            status = 'active',
            last_synced_at = now()
        returning {_COLUMNS}
        """,
        user_id,
        provider,
        external_account_id,
        external_email,
        scopes,
    )
    return _record(row)


async def set_status(
    conn: asyncpg.Connection, user_id: UUID, integration_id: UUID, status: str
) -> bool:
    row = await conn.fetchval(
        """
        update public.integrations set status = $3
         where id = $1 and user_id = $2
        returning id
        """,
        integration_id,
        user_id,
        status,
    )
    return row is not None


async def save_credentials(
    conn: asyncpg.Connection,
    user_id: UUID,
    integration_id: UUID,
    *,
    access_token_enc: bytes,
    refresh_token_enc: bytes | None,
    token_expires_at: datetime | None,
    scopes: str | None,
    token_type: str,
) -> None:
    await conn.execute(
        """
        insert into public.integration_credentials
            (integration_id, user_id, access_token_enc, refresh_token_enc,
             token_expires_at, scopes, token_type)
        values ($1, $2, $3, $4, $5, $6, $7)
        on conflict (integration_id) do update set
            access_token_enc = excluded.access_token_enc,
            refresh_token_enc = coalesce(
                excluded.refresh_token_enc, integration_credentials.refresh_token_enc
            ),
            token_expires_at = excluded.token_expires_at,
            scopes = excluded.scopes,
            token_type = excluded.token_type
        """,
        integration_id,
        user_id,
        access_token_enc,
        refresh_token_enc,
        token_expires_at,
        scopes,
        token_type,
    )


async def get_credentials(
    conn: asyncpg.Connection, user_id: UUID, integration_id: UUID
) -> CredentialRecord | None:
    row = await conn.fetchrow(
        """
        select integration_id, user_id, access_token_enc, refresh_token_enc,
               token_expires_at, scopes, token_type
          from public.integration_credentials
         where integration_id = $1 and user_id = $2
        """,
        integration_id,
        user_id,
    )
    if row is None:
        return None
    return CredentialRecord(
        integration_id=row["integration_id"],
        user_id=row["user_id"],
        access_token_enc=row["access_token_enc"],
        refresh_token_enc=row["refresh_token_enc"],
        token_expires_at=row["token_expires_at"],
        scopes=row["scopes"],
        token_type=row["token_type"],
    )


async def delete_credentials(conn: asyncpg.Connection, user_id: UUID, integration_id: UUID) -> None:
    await conn.execute(
        "delete from public.integration_credentials where integration_id = $1 and user_id = $2",
        integration_id,
        user_id,
    )


async def create_state(
    conn: asyncpg.Connection,
    *,
    state_hash: str,
    user_id: UUID,
    provider: str,
    scopes: str,
    expires_at: datetime,
) -> None:
    await conn.execute(
        """
        insert into public.integration_oauth_states
            (state_hash, user_id, provider, scopes, expires_at)
        values ($1, $2, $3, $4, $5)
        """,
        state_hash,
        user_id,
        provider,
        scopes,
        expires_at,
    )


async def consume_state(conn: asyncpg.Connection, state_hash: str):
    """Atomic single-use consumption; expired or replayed states return None."""
    return await conn.fetchrow(
        """
        update public.integration_oauth_states
           set consumed_at = now()
         where state_hash = $1 and consumed_at is null and expires_at > now()
        returning user_id, provider, scopes
        """,
        state_hash,
    )


async def delete_expired_states(conn: asyncpg.Connection) -> int:
    result = await conn.execute(
        "delete from public.integration_oauth_states where expires_at < now()"
    )
    return int(result.split()[-1])
