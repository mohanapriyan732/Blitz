"""Proactive intelligence: grounded suggestions, never autonomous actions.

Every suggestion is derived from durable data (approvals, workflows, goals,
automations, calendar) and carries an auditable reason. Generation is bounded,
deduplicated by stable keys, respects user preferences/quiet hours/daily caps
and only creates notifications - it never sends mail, cancels events or changes
consequential state.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.config import Settings
from app.contracts import (
    ProactivePreferencesResponse,
    ProactiveTickResponse,
)
from app.db import Database
from app.integrations.google import CalendarEvent, GoogleCalendarClient
from app.integrations.service import IntegrationService
from app.repositories import proactive, profiles

logger = logging.getLogger("blitz.proactive")

CalendarLoader = Callable[[UUID], Awaitable[list[CalendarEvent]]]

_CATEGORY_PREFERENCE = {
    "calendar_conflict": "calendar_suggestions",
    "upcoming_event": "calendar_suggestions",
    "approval_deadline": "approval_suggestions",
    "workflow_attention": "workflow_suggestions",
    "automation_upcoming": "workflow_suggestions",
    "goal_follow_up": "goal_suggestions",
    "project_follow_up": "goal_suggestions",
}


@dataclass(frozen=True)
class Candidate:
    category: str
    title: str
    body: str
    reason: str
    dedupe_key: str
    workflow_id: UUID | None = None
    approval_id: UUID | None = None
    memory_id: UUID | None = None
    expires_at: datetime | None = None


def _zone(name: str | None) -> ZoneInfo:
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ZoneInfo("UTC")


def _in_quiet_hours(now: datetime, prefs: ProactivePreferencesResponse, zone: ZoneInfo) -> bool:
    start, end = prefs.quiet_hours_start, prefs.quiet_hours_end
    if start is None or end is None or start == end:
        return False
    local = now.astimezone(zone).timetz().replace(tzinfo=None)
    if start < end:
        return start <= local < end
    return local >= start or local < end


def _category_enabled(prefs: ProactivePreferencesResponse, category: str) -> bool:
    attribute = _CATEGORY_PREFERENCE.get(category, "workflow_suggestions")
    return bool(getattr(prefs, attribute))


def _parse_moment(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class ProactiveService:
    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        notifier=None,
        calendar_events: CalendarLoader | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._notifier = notifier
        self._calendar_events = calendar_events or self._google_events
        self._clock = clock or (lambda: datetime.now(UTC))

    async def tick(self, *, limit: int | None = None) -> ProactiveTickResponse:
        """Bounded pass over users whose last run is stale. No background thread."""
        batch = limit or self._settings.proactive_batch_size
        async with self._db.connection() as conn:
            users = await proactive.list_due_users(
                conn,
                limit=batch,
                stale_minutes=self._settings.proactive_min_interval_minutes,
            )
        suggestions = notified = 0
        for user_id in users:
            try:
                created, pushed = await self.generate(user_id)
                suggestions += created
                notified += pushed
            except Exception:
                logger.warning("proactive generation failed")
        return ProactiveTickResponse(users=len(users), suggestions=suggestions, notified=notified)

    async def generate(self, user_id: UUID) -> tuple[int, int]:
        """Create grounded suggestions for one user; return (created, notified)."""
        now = self._clock()
        async with self._db.connection() as conn:
            prefs = await proactive.get_preferences(conn, user_id)
            if not prefs.enabled:
                return 0, 0
            profile = await profiles.get_by_user_id(conn, user_id)
            await proactive.expire_stale(conn, user_id)
            candidates: list[Candidate] = []
            candidates += await self._approval_candidates(conn, user_id)
            candidates += await self._workflow_candidates(conn, user_id)
            candidates += await self._goal_candidates(conn, user_id)
            candidates += await self._automation_candidates(conn, user_id)
        candidates += await self._calendar_candidates(user_id, now)
        candidates = candidates[: self._settings.proactive_max_per_run]

        zone = _zone(profile.timezone if profile else None)
        quiet = _in_quiet_hours(now, prefs, zone)
        async with self._db.connection() as conn:
            already_today = await proactive.count_notified_since(
                conn, user_id, now - timedelta(days=1)
            )
        created = notified = 0
        for candidate in candidates:
            if not _category_enabled(prefs, candidate.category):
                continue
            async with self._db.transaction() as conn:
                row = await proactive.insert_suggestion(
                    conn,
                    user_id,
                    category=candidate.category,
                    title=candidate.title,
                    body=candidate.body,
                    reason=candidate.reason,
                    dedupe_key=candidate.dedupe_key,
                    workflow_id=candidate.workflow_id,
                    approval_id=candidate.approval_id,
                    memory_id=candidate.memory_id,
                    expires_at=candidate.expires_at,
                )
            if row is None:
                continue
            created += 1
            if quiet or self._notifier is None:
                continue
            if already_today + notified >= prefs.max_per_day:
                continue
            try:
                await self._notifier.emit(
                    user_id,
                    "proactive_suggestion",
                    candidate.title,
                    candidate.body,
                    event_key=f"proactive:{row.id}",
                    workflow_id=candidate.workflow_id,
                    approval_id=candidate.approval_id,
                )
                async with self._db.connection() as conn:
                    await proactive.mark_notified(conn, row.id)
                notified += 1
            except Exception:
                logger.warning("proactive notification failed")
        async with self._db.connection() as conn:
            await proactive.mark_run(conn, user_id)
        return created, notified

    # -- grounded sources ---------------------------------------------------

    async def _approval_candidates(self, conn, user_id: UUID) -> list[Candidate]:
        rows = await proactive.expiring_approvals(conn, user_id, within_hours=24, limit=5)
        return [
            Candidate(
                category="approval_deadline",
                title="Approval expires soon",
                body=(
                    f"'{row['action_summary']}' needs a decision before "
                    f"{row['expires_at']:%Y-%m-%d %H:%M} UTC."
                ),
                reason=(
                    f"Approval {row['id']} is pending and expires at "
                    f"{row['expires_at'].isoformat()}."
                ),
                dedupe_key=f"approval_deadline:{row['id']}",
                approval_id=row["id"],
                expires_at=row["expires_at"],
            )
            for row in rows
        ]

    async def _workflow_candidates(self, conn, user_id: UUID) -> list[Candidate]:
        rows = await proactive.workflows_attention(conn, user_id, limit=5)
        candidates = []
        for row in rows:
            failed = row["status"] == "failed"
            candidates.append(
                Candidate(
                    category="workflow_attention",
                    title="Workflow failed" if failed else "Workflow paused",
                    body=f"'{row['title']}' is {row['status']} and may need attention.",
                    reason=(
                        f"Workflow {row['id']} has status {row['status']} since "
                        f"{row['updated_at'].isoformat()}."
                    ),
                    dedupe_key=f"workflow_attention:{row['id']}:{row['status']}",
                    workflow_id=row["id"],
                )
            )
        return candidates

    async def _goal_candidates(self, conn, user_id: UUID) -> list[Candidate]:
        rows = await proactive.stale_goal_memories(conn, user_id, older_than_days=7, limit=5)
        candidates = []
        for row in rows:
            project = row["kind"] == "project"
            category = "project_follow_up" if project else "goal_follow_up"
            candidates.append(
                Candidate(
                    category=category,
                    title="Continue your project" if project else "Continue your goal",
                    body=(
                        f"'{row['content'][:140]}' has not changed recently. Review the next step."
                    ),
                    reason=(
                        f"{row['kind']} memory {row['id']} was last updated "
                        f"{row['updated_at'].date().isoformat()}."
                    ),
                    dedupe_key=f"{category}:{row['id']}:{row['updated_at'].date().isoformat()}",
                    memory_id=row["id"],
                )
            )
        return candidates

    async def _automation_candidates(self, conn, user_id: UUID) -> list[Candidate]:
        rows = await proactive.upcoming_automations(conn, user_id, within_hours=24, limit=5)
        return [
            Candidate(
                category="automation_upcoming",
                title="Automation runs soon",
                body=f"'{row['title']}' is scheduled at {row['next_run_at']:%Y-%m-%d %H:%M} UTC.",
                reason=f"Automation {row['id']} has next_run_at {row['next_run_at'].isoformat()}.",
                dedupe_key=f"automation_upcoming:{row['id']}:{row['next_run_at'].isoformat()}",
            )
            for row in rows
        ]

    async def _calendar_candidates(self, user_id: UUID, now: datetime) -> list[Candidate]:
        try:
            events = await self._calendar_events(user_id)
        except Exception:
            # Proactivity must never fail because a provider is down.
            logger.warning("proactive calendar lookup failed")
            return []
        timed = [
            event
            for event in events
            if _parse_moment(event.start) is not None and _parse_moment(event.end) is not None
        ]
        candidates: list[Candidate] = []
        for index, first in enumerate(timed):
            for second in timed[index + 1 :]:
                first_start, first_end = _parse_moment(first.start), _parse_moment(first.end)
                second_start, second_end = _parse_moment(second.start), _parse_moment(second.end)
                if first_start < second_end and second_start < first_end:
                    ids = sorted([first.id, second.id])
                    candidates.append(
                        Candidate(
                            category="calendar_conflict",
                            title="Calendar conflict",
                            body=(
                                f"'{first.summary}' and '{second.summary}' overlap on "
                                f"{first_start.date().isoformat()}."
                            ),
                            reason=(
                                f"Events {ids[0]} and {ids[1]} overlap "
                                f"({first.start} - {first.end} / {second.start} - {second.end})."
                            ),
                            dedupe_key=(
                                f"calendar_conflict:{ids[0]}:{ids[1]}:"
                                f"{first_start.date().isoformat()}"
                            ),
                        )
                    )
                    if len([c for c in candidates if c.category == "calendar_conflict"]) >= 5:
                        break
        horizon = now + timedelta(hours=24)
        upcoming = [event for event in timed if now < _parse_moment(event.start) <= horizon][:3]
        candidates.extend(
            Candidate(
                category="upcoming_event",
                title="Upcoming event",
                body=f"'{event.summary}' starts at {event.start}.",
                reason=f"Calendar event {event.id} starts at {event.start}.",
                dedupe_key=f"upcoming_event:{event.id}:{event.start}",
            )
            for event in upcoming
        )
        return candidates

    async def _google_events(self, user_id: UUID) -> list[CalendarEvent]:
        try:
            token = await IntegrationService(self._db, self._settings).access_token(user_id)
        except Exception:
            return []  # no connected account: no calendar suggestions
        now = self._clock()
        async with httpx.AsyncClient(timeout=10.0) as http:
            return await GoogleCalendarClient(http, token).list_events(
                time_min=now,
                time_max=now + timedelta(days=self._settings.proactive_calendar_horizon_days),
                max_results=50,
            )

    # -- management ---------------------------------------------------------

    async def preferences(self, user_id: UUID) -> ProactivePreferencesResponse:
        async with self._db.connection() as conn:
            return await proactive.get_preferences(conn, user_id)

    async def update_preferences(self, user_id: UUID, payload) -> ProactivePreferencesResponse:
        async with self._db.transaction() as conn:
            return await proactive.update_preferences(conn, user_id, payload)

    async def suggestions(self, user_id: UUID, *, status: str, limit: int, offset: int):
        async with self._db.connection() as conn:
            return await proactive.list_suggestions(
                conn, user_id, status=status, limit=limit, offset=offset
            )

    async def dismiss(self, user_id: UUID, suggestion_id: UUID):
        async with self._db.connection() as conn:
            return await proactive.dismiss(conn, user_id, suggestion_id)
