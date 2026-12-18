"""Conservative retention for eligible non-audit records.

Never deletes: active workflows, pending approvals, idempotency records that
may still be replayed, or append-only audit logs. Occurrences that produced a
workflow execution are retained with that execution history; only `skipped`
occurrences are eligible.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.config import Settings
from app.db import Database
from app.repositories import dispatch_replays


@dataclass(frozen=True)
class RetentionReport:
    notifications: int
    device_commands: int
    occurrences: int
    dispatch_replays: int


class RetentionService:
    def __init__(self, *, db: Database, settings: Settings) -> None:
        self._db = db
        self._settings = settings

    async def apply(self) -> RetentionReport:
        now = datetime.now(UTC)
        notification_cutoff = now - timedelta(days=self._settings.notification_retention_days)
        command_cutoff = now - timedelta(days=self._settings.device_command_retention_days)
        occurrence_cutoff = now - timedelta(days=self._settings.occurrence_retention_days)

        async with self._db.transaction() as conn:
            notifications = await conn.fetchval(
                """
                with removed as (
                    delete from public.notifications
                     where created_at < $1 and read_at is not null
                    returning id
                ) select count(*) from removed
                """,
                notification_cutoff,
            )
            commands = await conn.fetchval(
                """
                with removed as (
                    delete from public.device_commands
                     where created_at < $1
                       and status in ('acked', 'failed', 'expired', 'cancelled')
                    returning id
                ) select count(*) from removed
                """,
                command_cutoff,
            )
            occurrences = await conn.fetchval(
                """
                with removed as (
                    delete from public.scheduled_occurrences
                     where created_at < $1
                       and status = 'skipped'
                       and workflow_execution_id is null
                    returning id
                ) select count(*) from removed
                """,
                occurrence_cutoff,
            )
            replays = await dispatch_replays.cleanup(conn)

        return RetentionReport(
            notifications=notifications,
            device_commands=commands,
            occurrences=occurrences,
            dispatch_replays=replays,
        )
