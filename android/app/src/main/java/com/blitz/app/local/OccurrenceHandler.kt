package com.blitz.app.local

import com.blitz.app.data.local.BlitzDao
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.time.Duration
import java.time.Instant
import java.time.ZoneId

sealed interface OccurrenceOutcome {
    data object Ignored : OccurrenceOutcome
    data class Handled(
        val posted: Boolean,
        val nextOccurrenceMillis: Long?,
        val missedCount: Int = 0,
    ) : OccurrenceOutcome
    data class Failed(val reason: String) : OccurrenceOutcome
}

/**
 * Handles one AlarmManager broadcast for a schedule occurrence.
 *
 * Guarantees:
 * - an occurrence is handled at most once in normal operation: the
 *   PendingIntent carries the intended occurrence and stale/duplicate
 *   broadcasts are ignored;
 * - the owner is checked before and after posting to prevent cross-account
 *   notification leakage;
 * - a posted notification is recorded only when the platform accepted it;
 * - recurring schedules advance to exactly one next occurrence and re-arm.
 *
 * Residual: a process crash between posting and persisting can redeliver on a
 * later retry (at-least-once). Atomicity across a notification and Room is not
 * possible; never silently skipping is preferred over possibly duplicating.
 */
class OccurrenceHandler(
    private val dao: BlitzDao,
    private val driver: ScheduleDriver,
    private val notifier: ScheduleNotifier,
    private val permissions: LocalPermissionChecker,
    private val clock: LocalClock,
    private val ownerId: () -> String,
    private val calculator: RecurrenceCalculator = RecurrenceCalculator(),
    private val mutex: Mutex = Mutex(),
) {
    suspend fun onAlarmFired(
        scheduleId: String,
        occurrenceMillis: Long?,
    ): OccurrenceOutcome = mutex.withLock {
        val schedule = dao.localSchedule(scheduleId) ?: return@withLock OccurrenceOutcome.Ignored
        val now = clock.now()
        val nowMillis = now.toInstant().toEpochMilli()

        // Another account is active: never expose its reminder contents.
        if (schedule.ownerId != ownerId()) {
            driver.cancel(schedule)
            notifier.cancel(schedule.id.hashCode())
            return@withLock OccurrenceOutcome.Ignored
        }
        if (schedule.status != "scheduled") return@withLock OccurrenceOutcome.Ignored
        // Legacy PendingIntents carry no occurrence; recurring rows always do.
        if (occurrenceMillis == null && schedule.isRecurring) {
            return@withLock OccurrenceOutcome.Ignored
        }
        if (occurrenceMillis != null && occurrenceMillis != schedule.targetEpochMillis) {
            return@withLock OccurrenceOutcome.Ignored
        }

        val intended = Instant.ofEpochMilli(schedule.targetEpochMillis)
        val lateMinutes = Duration.between(intended, now.toInstant()).toMinutes()
        val lateSuffix = if (lateMinutes >= 1) " (due $lateMinutes min ago)" else ""
        val shown = notifier.show(
            schedule.label,
            "${schedule.type.lowercase().replaceFirstChar { it.uppercase() }} is due$lateSuffix",
            schedule.id.hashCode(),
        )
        // The account can change while show() runs (it is outside the session's
        // own lock). Re-check and retract before persisting anything.
        if (schedule.ownerId != ownerId()) {
            notifier.cancel(schedule.id.hashCode())
            return@withLock OccurrenceOutcome.Ignored
        }
        // "posted" only means the platform accepted the notification (verified
        // active where the API allows). It never means the user saw it.
        val outcome = if (shown) "posted" else "blocked"

        if (!schedule.isRecurring) {
            dao.upsertLocalSchedule(
                schedule.copy(
                    status = if (shown) "delivered" else "missed",
                    lastOccurrenceEpochMillis = schedule.targetEpochMillis,
                    lastOutcome = outcome,
                    updatedAtMillis = nowMillis,
                )
            )
            return@withLock OccurrenceOutcome.Handled(shown, null)
        }

        val spec = schedule.recurrenceSpec()
        val hour = schedule.recurrenceHour
        val minute = schedule.recurrenceMinute
        if (spec == null || hour == null || minute == null) {
            dao.setLocalScheduleStatus(schedule.id, "failed", nowMillis)
            return@withLock OccurrenceOutcome.Failed(
                "Recurring schedule is missing its recurrence definition"
            )
        }
        val after = if (now.toInstant().isAfter(intended)) now.toInstant() else intended.plusMillis(1)
        val advance = calculator.advance(
            spec, hour, minute, ZoneId.of(schedule.timezoneId), intended, after,
        )
        val next = advance.next
        if (next == null) {
            dao.setLocalScheduleStatus(schedule.id, "failed", nowMillis)
            return@withLock OccurrenceOutcome.Failed("Could not compute the next occurrence")
        }
        val updated = schedule.copy(
            targetEpochMillis = next.toEpochMilli(),
            lastOccurrenceEpochMillis = schedule.targetEpochMillis,
            lastOutcome = outcome,
            // The occurrence just handled is not "missed"; only skipped ones are.
            missedCount = schedule.missedCount + (advance.missedCount - 1).coerceAtLeast(0),
            updatedAtMillis = nowMillis,
        )
        dao.upsertLocalSchedule(updated)
        val arm = driver.schedule(updated)
        if (!arm.accepted) {
            dao.setLocalScheduleStatus(schedule.id, "failed", nowMillis)
            return@withLock OccurrenceOutcome.Failed(
                arm.reason ?: "Android rejected the next occurrence"
            )
        }
        val exact = arm.exact && permissions.canScheduleExactAlarms()
        if (exact != updated.exactScheduled) {
            dao.upsertLocalSchedule(updated.copy(exactScheduled = exact, updatedAtMillis = nowMillis))
        }
        return@withLock OccurrenceOutcome.Handled(shown, next.toEpochMilli(), advance.missedCount)
    }
}
