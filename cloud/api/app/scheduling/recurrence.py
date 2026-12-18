"""Validated recurrence format and DST-aware occurrence calculation.

We accept a restricted, explicit JSON schedule - never arbitrary RRULE strings:

    {"freq": "once"|"daily"|"weekly"|"monthly", "interval": 1..365,
     "hour": 0..23, "minute": 0..59,
     "byweekday": [0..6],        # weekly only, Mon=0
     "bymonthday": 1..31,        # monthly only
     "scheduled_at": "ISO-8601"  # once only, UTC instant}

DST policy:
- A local time that does not exist (spring forward) shifts to the first valid
  instant after the gap.
- A local time that occurs twice (fall back) resolves to the *earlier* instant
  (fold=0).
- Occurrence identity is the UTC instant, so a DST shift can never duplicate a
  run.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    freq: str
    interval: int = Field(default=1, ge=1, le=365)
    hour: int = Field(default=0, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    byweekday: list[int] = Field(default_factory=list)
    bymonthday: int | None = Field(default=None, ge=1, le=31)
    scheduled_at: datetime | None = None

    @field_validator("freq")
    @classmethod
    def _freq(cls, value: str) -> str:
        if value not in ("once", "daily", "weekly", "monthly"):
            raise ValueError("freq must be once, daily, weekly or monthly")
        return value

    @field_validator("byweekday")
    @classmethod
    def _weekdays(cls, value: list[int]) -> list[int]:
        if any(day < 0 or day > 6 for day in value):
            raise ValueError("byweekday values must be 0..6")
        if len(value) != len(set(value)):
            raise ValueError("byweekday values must be unique")
        return value

    @model_validator(mode="after")
    def _shape(self):
        if self.freq == "once" and self.scheduled_at is None:
            raise ValueError("once schedules require scheduled_at")
        if self.freq != "once" and self.scheduled_at is not None:
            raise ValueError("scheduled_at is only valid for once schedules")
        if self.freq == "weekly" and not self.byweekday:
            raise ValueError("weekly schedules require byweekday")
        if self.freq != "weekly" and self.byweekday:
            raise ValueError("byweekday is only valid for weekly schedules")
        if self.freq == "monthly" and self.bymonthday is None:
            raise ValueError("monthly schedules require bymonthday")
        if self.freq != "monthly" and self.bymonthday is not None:
            raise ValueError("bymonthday is only valid for monthly schedules")
        if self.scheduled_at is not None and self.scheduled_at.tzinfo is None:
            raise ValueError("scheduled_at must be timezone-aware")
        return self

    def to_dict(self) -> dict:
        data = self.model_dump(mode="json")
        return {key: value for key, value in data.items() if value is not None}


def validate_timezone(name: str) -> ZoneInfo:
    if not name or len(name) > 64:
        raise ValueError("invalid timezone")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("unknown IANA timezone") from exc


def _matches(day: date, schedule: Schedule) -> bool:
    if schedule.freq == "daily":
        return (day.toordinal() % schedule.interval) == 0
    if schedule.freq == "weekly":
        return (
            day.weekday() in schedule.byweekday and (day.toordinal() // 7 % schedule.interval) == 0
        )
    if schedule.freq == "monthly":
        if day.day != schedule.bymonthday:
            return False
        month_index = day.year * 12 + day.month
        return month_index % schedule.interval == 0
    return False


def resolve_local(naive: datetime, zone: ZoneInfo) -> datetime:
    """Resolve a naive local time to UTC per the documented DST policy."""
    first = naive.replace(tzinfo=zone, fold=0)
    roundtrip = first.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
    if roundtrip == naive:
        return first.astimezone(UTC)  # unambiguous, or first occurrence
    # Nonexistent local time: shift by the gap to the first valid instant.
    second = naive.replace(tzinfo=zone, fold=1)
    gap = second.utcoffset() - first.utcoffset()
    shifted = (naive + gap).replace(tzinfo=zone, fold=0)
    return shifted.astimezone(UTC)


def next_occurrence_after(
    after_utc: datetime, schedule: Schedule, timezone_name: str
) -> datetime | None:
    """First UTC instant strictly after ``after_utc`` matching the schedule."""
    if after_utc.tzinfo is None:
        raise ValueError("after_utc must be timezone-aware")
    zone = validate_timezone(timezone_name)
    if schedule.freq == "once":
        candidate = schedule.scheduled_at.astimezone(UTC)
        return candidate if candidate > after_utc else None

    local_now = after_utc.astimezone(zone).replace(tzinfo=None)
    day = local_now.date()
    # A finite horizon keeps a malformed schedule from looping forever.
    for _ in range(366 * 5):
        if _matches(day, schedule):
            naive = datetime.combine(day, time(hour=schedule.hour, minute=schedule.minute))
            candidate = resolve_local(naive, zone)
            if candidate > after_utc:
                return candidate
        day += timedelta(days=1)
    return None


def first_occurrence(schedule: Schedule, timezone_name: str) -> datetime:
    if schedule.freq == "once":
        return schedule.scheduled_at.astimezone(UTC)
    zone = validate_timezone(timezone_name)
    naive_now = datetime.now(zone).replace(tzinfo=None)
    return resolve_local(
        datetime.combine(naive_now.date(), time(hour=schedule.hour, minute=schedule.minute)),
        zone,
    )
