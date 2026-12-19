package com.blitz.app.local

import com.blitz.app.data.local.LocalScheduleEntity
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalTime
import java.time.YearMonth
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * Deterministic next-occurrence engine for the supported recurrence contract.
 *
 * Semantics:
 * - Occurrences are wall-clock times in the schedule's stored IANA zone.
 * - DST gaps resolve forward (java.time), overlaps take the earlier offset.
 * - MONTHLY skips months that do not contain the selected day (31st is not
 *   clamped to the last day).
 * - A device timezone change does not re-anchor a stored schedule.
 */
class RecurrenceCalculator {
    data class AdvanceResult(val missedCount: Int, val next: Instant?)

    fun next(
        spec: RecurrenceSpec,
        hour: Int,
        minute: Int,
        zone: ZoneId,
        after: Instant,
    ): Instant? {
        val afterLocal = after.atZone(zone)
        val time = LocalTime.of(hour, minute)
        when (spec) {
            RecurrenceSpec.Daily -> {
                var date = afterLocal.toLocalDate()
                repeat(3) {
                    val candidate = ZonedDateTime.of(date, time, zone).toInstant()
                    if (candidate.isAfter(after)) return candidate
                    date = date.plusDays(1)
                }
                return null
            }
            is RecurrenceSpec.Weekly -> {
                if (spec.days.isEmpty()) return null
                for (offset in 0..8) {
                    val date = afterLocal.toLocalDate().plusDays(offset.toLong())
                    if (date.dayOfWeek !in spec.days) continue
                    val candidate = ZonedDateTime.of(date, time, zone).toInstant()
                    if (candidate.isAfter(after)) return candidate
                }
                return null
            }
            is RecurrenceSpec.Monthly -> {
                if (spec.dayOfMonth !in 1..31) return null
                var month = YearMonth.from(afterLocal)
                repeat(25) {
                    if (spec.dayOfMonth <= month.lengthOfMonth()) {
                        val candidate = ZonedDateTime.of(
                            month.atDay(spec.dayOfMonth), time, zone,
                        ).toInstant()
                        if (candidate.isAfter(after)) return candidate
                    }
                    month = month.plusMonths(1)
                }
                return null
            }
        }
    }

    /**
     * Advances from an occurrence that was due at or before [now].
     * Returns how many occurrences elapsed and the next future occurrence.
     */
    fun advance(
        spec: RecurrenceSpec,
        hour: Int,
        minute: Int,
        zone: ZoneId,
        dueAt: Instant,
        now: Instant,
        cap: Int = 100,
    ): AdvanceResult {
        var next = next(spec, hour, minute, zone, dueAt.minusMillis(1))
            ?: return AdvanceResult(0, null)
        var count = 0
        while (!next.isAfter(now)) {
            count++
            if (count >= cap) {
                return AdvanceResult(count, next(spec, hour, minute, zone, now))
            }
            next = next(spec, hour, minute, zone, next) ?: return AdvanceResult(count, null)
        }
        return AdvanceResult(count, next)
    }
}

enum class RecurrenceKind { NONE, DAILY, WEEKLY, MONTHLY }

fun RecurrenceSpec.kindName(): String = when (this) {
    RecurrenceSpec.Daily -> "DAILY"
    is RecurrenceSpec.Weekly -> "WEEKLY"
    is RecurrenceSpec.Monthly -> "MONTHLY"
}

fun RecurrenceSpec.weekdaysCsv(): String? = (this as? RecurrenceSpec.Weekly)
    ?.days?.sortedBy { it.value }?.joinToString(",") { it.value.toString() }

fun RecurrenceSpec.dayOfMonth(): Int? = (this as? RecurrenceSpec.Monthly)?.dayOfMonth

fun LocalScheduleEntity.recurrenceSpec(): RecurrenceSpec? = when (recurrenceKind) {
    "DAILY" -> RecurrenceSpec.Daily
    "WEEKLY" -> {
        val days = recurrenceWeekdays.orEmpty().split(",")
            .mapNotNull { it.trim().toIntOrNull() }
            .filter { it in 1..7 }
            .mapNotNull { runCatching { DayOfWeek.of(it) }.getOrNull() }
            .toSet()
        if (days.isEmpty()) null else RecurrenceSpec.Weekly(days)
    }
    "MONTHLY" -> recurrenceDayOfMonth
        ?.takeIf { it in 1..31 }
        ?.let { RecurrenceSpec.Monthly(it) }
    else -> null
}

fun describeRecurrence(entity: LocalScheduleEntity): String? {
    val hour = entity.recurrenceHour ?: return null
    val minute = entity.recurrenceMinute ?: return null
    val time = String.format(java.util.Locale.ROOT, "%02d:%02d", hour, minute)
    return when (entity.recurrenceKind) {
        "DAILY" -> "Every day at $time"
        "WEEKLY" -> {
            val days = entity.recurrenceWeekdays.orEmpty().split(",")
                .mapNotNull { it.trim().toIntOrNull() }
                .mapNotNull { runCatching { DayOfWeek.of(it) }.getOrNull() }
                .sortedBy { it.value }
                .joinToString(", ") { it.name.lowercase().replaceFirstChar { c -> c.uppercase() }.take(3) }
            if (days.isBlank()) null else "Every $days at $time"
        }
        "MONTHLY" -> entity.recurrenceDayOfMonth?.let { "Monthly on day $it at $time" }
        else -> null
    }
}
