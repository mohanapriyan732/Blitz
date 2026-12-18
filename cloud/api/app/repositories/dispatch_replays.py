"""Replay-protection repository for signed internal dispatch requests."""

from datetime import UTC, datetime, timedelta

import asyncpg


async def claim_nonce(conn: asyncpg.Connection, nonce: str, *, ttl_seconds: int) -> bool:
    """Insert a nonce once. False means replay (primary-key conflict)."""
    expires_at = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
    result = await conn.fetchval(
        """
        insert into public.dispatch_replays (nonce, expires_at)
        values ($1, $2)
        on conflict (nonce) do nothing
        returning nonce
        """,
        nonce,
        expires_at,
    )
    return result is not None


async def cleanup(conn: asyncpg.Connection) -> int:
    return await conn.fetchval("select public.cleanup_dispatch_replays()")
