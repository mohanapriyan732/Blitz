"""Durable per-device push delivery outbox.

States: queued -> sending -> sent | retrying -> sending ... | failed | skipped.
A `sent` row only means FCM accepted the message; it never implies the user saw
or read the notification.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg


@dataclass(frozen=True)
class DeliveryClaim:
    id: UUID
    notification_id: UUID
    user_id: UUID
    device_id: UUID
    type: str
    attempts: int


@dataclass(frozen=True)
class DeliveryDevice:
    token: str | None
    is_active: bool


async def enqueue_for_devices(
    conn: asyncpg.Connection, *, notification_id: UUID, user_id: UUID
) -> int:
    """One row per active device with a token; idempotent by unique constraint."""
    result = await conn.execute(
        """
        insert into public.notification_deliveries (notification_id, user_id, device_id)
        select $1, $2, d.id
          from public.devices d
         where d.user_id = $2
           and d.is_active
           and d.fcm_token is not null
        on conflict (notification_id, device_id) do nothing
        """,
        notification_id,
        user_id,
    )
    return int(result.split()[-1])


async def recover_expired_leases(conn: asyncpg.Connection) -> int:
    result = await conn.execute(
        """
        update public.notification_deliveries
           set status = 'retrying', lease_expires_at = null, next_attempt_at = now()
         where status = 'sending' and lease_expires_at < now()
        """
    )
    return int(result.split()[-1])


async def claim(conn: asyncpg.Connection, *, limit: int, lease_seconds: int) -> list[DeliveryClaim]:
    rows = await conn.fetch(
        """
        update public.notification_deliveries d
           set status = 'sending',
               attempts = d.attempts + 1,
               lease_expires_at = now() + make_interval(secs => $2)
          from public.notifications n
         where n.id = d.notification_id
           and d.id in (
               select id
                 from public.notification_deliveries
                where status in ('queued', 'retrying')
                  and next_attempt_at <= now()
                order by next_attempt_at
                for update skip locked
                limit $1
           )
        returning d.id, d.notification_id, d.user_id, d.device_id, d.attempts, n.type
        """,
        limit,
        lease_seconds,
    )
    return [
        DeliveryClaim(
            id=row["id"],
            notification_id=row["notification_id"],
            user_id=row["user_id"],
            device_id=row["device_id"],
            type=row["type"],
            attempts=row["attempts"],
        )
        for row in rows
    ]


async def device_for(conn: asyncpg.Connection, user_id: UUID, device_id: UUID) -> DeliveryDevice:
    row = await conn.fetchrow(
        "select fcm_token, is_active from public.devices where id = $1 and user_id = $2",
        device_id,
        user_id,
    )
    if row is None:
        return DeliveryDevice(token=None, is_active=False)
    return DeliveryDevice(token=row["fcm_token"], is_active=row["is_active"])


async def mark_sent(conn: asyncpg.Connection, delivery_id: UUID) -> None:
    await conn.execute(
        """
        update public.notification_deliveries
           set status = 'sent', sent_at = now(), lease_expires_at = null, last_error = null
         where id = $1
        """,
        delivery_id,
    )


async def mark_retry(
    conn: asyncpg.Connection,
    delivery_id: UUID,
    *,
    error: str,
    next_attempt_at: datetime,
) -> None:
    await conn.execute(
        """
        update public.notification_deliveries
           set status = 'retrying', lease_expires_at = null, last_error = $2,
               next_attempt_at = $3
         where id = $1
        """,
        delivery_id,
        error[:500],
        next_attempt_at,
    )


async def mark_failed(conn: asyncpg.Connection, delivery_id: UUID, *, error: str) -> None:
    await conn.execute(
        """
        update public.notification_deliveries
           set status = 'failed', lease_expires_at = null, last_error = $2
         where id = $1
        """,
        delivery_id,
        error[:500],
    )


async def mark_skipped(conn: asyncpg.Connection, delivery_id: UUID, *, reason: str) -> None:
    await conn.execute(
        """
        update public.notification_deliveries
           set status = 'skipped', lease_expires_at = null, last_error = $2
         where id = $1
        """,
        delivery_id,
        reason[:500],
    )


async def clear_device_token(conn: asyncpg.Connection, user_id: UUID, device_id: UUID) -> None:
    await conn.execute(
        """
        update public.devices
           set fcm_token = null, fcm_token_updated_at = now()
         where id = $1 and user_id = $2
        """,
        device_id,
        user_id,
    )
