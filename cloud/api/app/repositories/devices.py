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
