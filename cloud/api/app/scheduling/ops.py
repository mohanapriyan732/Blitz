"""Operational visibility: cheap aggregate counts from PostgreSQL."""

from dataclasses import dataclass

from app.db import Database


@dataclass(frozen=True)
class OpsMetrics:
    due_schedules: int
    pending_occurrences: int
    pending_workflows: int
    expired_leases: int
    retry_backlog: int
    failed_workflows: int
    pending_notifications: int
    pending_device_commands: int


class OpsService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def metrics(self) -> OpsMetrics:
        async with self._db.connection() as conn:
            due = await conn.fetchval(
                """
                select count(*) from public.automations
                 where status = 'active' and next_run_at <= now()
                """
            )
            pending_occ = await conn.fetchval(
                "select count(*) from public.scheduled_occurrences where status = 'pending'"
            )
            pending_wf = await conn.fetchval(
                "select count(*) from public.workflow_executions where status = 'pending'"
            )
            expired = await conn.fetchval(
                """
                select (
                  (select count(*) from public.workflow_executions
                    where lease_expires_at is not null and lease_expires_at < now())
                  + (select count(*) from public.step_executions
                      where status = 'running' and lease_expires_at is not null
                        and lease_expires_at < now())
                )
                """
            )
            retry = await conn.fetchval(
                "select count(*) from public.workflow_steps where status = 'retry_wait'"
            )
            failed = await conn.fetchval(
                "select count(*) from public.workflows where status = 'failed'"
            )
            pending_notifications = await conn.fetchval(
                "select count(*) from public.notifications where read_at is null"
            )
            pending_commands = await conn.fetchval(
                "select count(*) from public.device_commands where status in ('pending', 'claimed')"
            )
        return OpsMetrics(
            due_schedules=due,
            pending_occurrences=pending_occ,
            pending_workflows=pending_wf,
            expired_leases=expired,
            retry_backlog=retry,
            failed_workflows=failed,
            pending_notifications=pending_notifications,
            pending_device_commands=pending_commands,
        )
