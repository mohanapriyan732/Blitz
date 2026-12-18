"""Cloud-side device command contract (Android client arrives in M5)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.config import Settings
from app.contracts import DeviceAckRequest, DeviceCommandCreate
from app.db import Database
from app.errors import ApiError, ErrorCode, not_found
from app.repositories import device_commands, devices

# Only these device tools may be requested through the cloud contract. They
# are declared here, not executable in M4C - Android implements them in M5.
DEVICE_TOOL_ALLOWLIST = frozenset(
    {
        "device.alarm.create",
        "device.alarm.cancel",
        "device.timer.create",
        "device.reminder.create",
        "device.notification.show",
    }
)


class DeviceCommandService:
    def __init__(self, *, db: Database, settings: Settings) -> None:
        self._db = db
        self._settings = settings

    async def create(self, user_id: UUID, payload: DeviceCommandCreate):
        if payload.tool_id not in DEVICE_TOOL_ALLOWLIST:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Unsupported device tool")
        if not payload.payload or len(str(payload.payload)) > 16_384:
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, "Invalid command payload")
        async with self._db.connection() as conn:
            device = await devices.get_by_id(conn, user_id, payload.device_id)
            if device is None or not device.is_active:
                raise not_found("Device")
            expires_at = datetime.now(UTC) + timedelta(seconds=payload.ttl_seconds)
            return await device_commands.create(
                conn,
                user_id=user_id,
                device_id=payload.device_id,
                tool_id=payload.tool_id,
                payload=payload.payload,
                idempotency_key=payload.idempotency_key,
                expires_at=expires_at,
            )

    async def list(
        self,
        user_id: UUID,
        *,
        limit: int,
        offset: int,
        device_id: UUID | None = None,
        status: str | None = None,
    ):
        async with self._db.connection() as conn:
            return await device_commands.list_page(
                conn, user_id, limit=limit, offset=offset, device_id=device_id, status=status
            )

    async def get(self, user_id: UUID, command_id: UUID):
        async with self._db.connection() as conn:
            record = await device_commands.get(conn, user_id, command_id)
        if record is None:
            raise not_found("Device command")
        return record

    async def poll(self, user_id: UUID, *, device_id: UUID, limit: int) -> list:
        """Authenticated device retrieval: claim pending commands for a device."""
        async with self._db.transaction() as conn:
            device = await devices.get_by_id(conn, user_id, device_id)
            if device is None or not device.is_active:
                raise not_found("Device")
            await device_commands.expire_stale(conn)
            rows, _ = await device_commands.list_page(
                conn,
                user_id,
                limit=limit,
                offset=0,
                device_id=device_id,
                status="pending",
            )
            claimed = []
            for row in rows:
                updated = await device_commands.claim(conn, user_id, row.id, device_id)
                if updated is not None:
                    claimed.append(updated)
        return claimed

    async def acknowledge(
        self, user_id: UUID, command_id: UUID, device_id: UUID, payload: DeviceAckRequest
    ):
        """Only the owning device's authenticated ack can confirm execution."""
        async with self._db.connection() as conn:
            device = await devices.get_by_id(conn, user_id, device_id)
            if device is None:
                raise not_found("Device")
            result = await device_commands.acknowledge(
                conn,
                user_id,
                command_id,
                device_id,
                result=payload.result,
                error_category=payload.error_category,
            )
        if result is None:
            raise ApiError(
                409,
                ErrorCode.CONFLICT,
                "Command cannot be acknowledged (unknown, expired, or already acked)",
            )
        return result
