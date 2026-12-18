"""Recurrence validation, timezone and DST behavior (stdlib zoneinfo)."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.scheduling.recurrence import (
    Schedule,
    next_occurrence_after,
    resolve_local,
    validate_timezone,
)


def test_daily_schedule_validation():
    schedule = Schedule.model_validate({"freq": "daily", "hour": 9, "minute": 30})
    assert schedule.freq == "daily"
    assert schedule.to_dict()["hour"] == 9


@pytest.mark.parametrize(
    "raw",
    [
        {"freq": "yearly"},
        {"freq": "daily", "hour": 24},
        {"freq": "daily", "bogus": 1},
        {"freq": "weekly"},
        {"freq": "monthly"},
        {"freq": "once"},
        {"freq": "once", "scheduled_at": datetime(2026, 1, 1)},
        {"freq": "daily", "interval": 0},
    ],
)
def test_invalid_schedules_rejected(raw):
    with pytest.raises(ValueError):
        Schedule.model_validate(raw)


def test_unknown_timezone_rejected():
    with pytest.raises(ValueError):
        validate_timezone("Mars/Olympus")


def test_daily_next_occurrence_is_utc():
    schedule = Schedule.model_validate({"freq": "daily", "hour": 12})
    after = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    result = next_occurrence_after(after, schedule, "UTC")
    assert result == datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    assert result > after


def test_spring_forward_gap_shifts_forward():
    zone = ZoneInfo("America/New_York")
    # 2026-03-08 02:30 does not exist (02:00 -> 03:00).
    resolved = resolve_local(datetime(2026, 3, 8, 2, 30), zone)
    assert resolved == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)  # 03:30 EDT


def test_fall_back_overlap_uses_earlier_instant():
    zone = ZoneInfo("America/New_York")
    resolved = resolve_local(datetime(2026, 11, 1, 1, 30), zone)
    assert resolved == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)  # EDT, not EST


def test_weekly_recurrence_uses_timezone():
    schedule = Schedule.model_validate({"freq": "weekly", "byweekday": [0], "hour": 9, "minute": 0})
    after = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)  # Thursday
    result = next_occurrence_after(after, schedule, "UTC")
    assert result.weekday() == 0
    assert result == datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


def test_once_past_returns_none():
    schedule = Schedule.model_validate(
        {
            "freq": "once",
            "scheduled_at": datetime(2026, 1, 1, tzinfo=UTC).isoformat(),
        }
    )
    assert next_occurrence_after(datetime(2026, 6, 1, tzinfo=UTC), schedule, "UTC") is None
