"""Device repository."""

from uuid import UUID

import asyncpg

from app.contracts import DeviceCreate, DeviceResponse

_COLUMNS = (
    "id, device_name, platform, app_version, android_sdk, timezone, "
    "is_active, last_seen_at, created_at, updated_at"
)


def _to_device(row: asyncpg.Record) -> DeviceResponse:
    return DeviceResponse(
        id=row["id"],
        device_name=row["device_name"],
        platform=row["platform"],
        app_version=row["app_version"],
        android_sdk=row["android_sdk"],
        timezone=row["timezone"],
        is_active=row["is_active"],
        last_seen_at=row["last_seen_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def list_page(
    conn: asyncpg.Connection, user_id: UUID, *, limit: int, offset: int
) -> tuple[list[DeviceResponse], bool]:
    rows = await conn.fetch(
        f"""
        select {_COLUMNS}
          from public.devices
         where user_id = $1 and is_active
         order by created_at desc, id desc
         limit $2 offset $3
        """,
        user_id,
        limit + 1,
        offset,
    )
    return [_to_device(row) for row in rows[:limit]], len(rows) > limit


async def create(conn: asyncpg.Connection, user_id: UUID, payload: DeviceCreate) -> DeviceResponse:
    row = await conn.fetchrow(
        f"""
        insert into public.devices
            (user_id, device_name, platform, app_version, android_sdk,
             fcm_token, fcm_token_updated_at, timezone, last_seen_at)
        values
            ($1, $2, $3, $4, $5, $6,
             case when $6::text is null then null else now() end, $7, now())
        returning {_COLUMNS}
        """,
        user_id,
        payload.device_name,
        payload.platform,
        payload.app_version,
        payload.android_sdk,
        payload.fcm_token,
        payload.timezone,
    )
    return _to_device(row)


async def deactivate(conn: asyncpg.Connection, user_id: UUID, device_id: UUID) -> bool:
    """Soft-delete: keep the row for execution history, revoke the push token."""
    row = await conn.fetchval(
        """
        update public.devices
           set is_active = false, fcm_token = null
         where id = $1 and user_id = $2 and is_active
        returning id
        """,
        device_id,
        user_id,
    )
    return row is not None


async def get_by_id(
    conn: asyncpg.Connection, user_id: UUID, device_id: UUID
) -> DeviceResponse | None:
    row = await conn.fetchrow(
        f"select {_COLUMNS} from public.devices where id = $1 and user_id = $2",
        device_id,
        user_id,
    )
    return _to_device(row) if row else None


async def clear_token_everywhere(
    conn: asyncpg.Connection, token: str, *, keep_device_id: UUID | None = None
) -> int:
    """A push token belongs to one physical device: detach it from stale rows.

    This never grants access - it only stops deliveries to the old owner.
    """
    result = await conn.execute(
        """
        update public.devices
           set fcm_token = null, fcm_token_updated_at = now()
         where fcm_token = $1 and ($2::uuid is null or id <> $2)
        """,
        token,
        keep_device_id,
    )
    return int(result.split()[-1])


async def set_push_token(
    conn: asyncpg.Connection, user_id: UUID, device_id: UUID, token: str
) -> bool:
    """Register/rotate the token of one owned device (caller holds a transaction)."""
    owned = await conn.fetchval(
        "select 1 from public.devices where id = $1 and user_id = $2 and is_active",
        device_id,
        user_id,
    )
    if not owned:
        return False
    await clear_token_everywhere(conn, token, keep_device_id=device_id)
    await conn.execute(
        """
        update public.devices
           set fcm_token = $1, fcm_token_updated_at = now(), last_seen_at = now()
         where id = $2 and user_id = $3
        """,
        token,
        device_id,
        user_id,
    )
    return True


async def clear_push_token(conn: asyncpg.Connection, user_id: UUID, device_id: UUID) -> bool:
    row = await conn.fetchval(
        """
        update public.devices
           set fcm_token = null, fcm_token_updated_at = now()
         where id = $1 and user_id = $2
         returning id
        """,
        device_id,
        user_id,
    )
    return row is not None
