"""Profile repository (read-only in M2; writes stay server-side)."""

from uuid import UUID

import asyncpg

from app.contracts import ProfileResponse


async def get_by_user_id(conn: asyncpg.Connection, user_id: UUID) -> ProfileResponse | None:
    """Fetch the caller's own profile. There is no lookup by arbitrary id."""
    row = await conn.fetchrow(
        """
        select display_name, timezone, locale, preferences,
               daily_ai_request_limit, created_at, updated_at
          from public.profiles
         where id = $1
        """,
        user_id,
    )
    if row is None:
        return None
    return ProfileResponse(
        display_name=row["display_name"],
        timezone=row["timezone"],
        locale=row["locale"],
        preferences=row["preferences"],
        daily_ai_request_limit=row["daily_ai_request_limit"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
