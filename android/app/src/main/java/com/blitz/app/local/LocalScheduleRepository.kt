package com.blitz.app.local

import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.LocalScheduleEntity
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.UUID

/**
 * Room-authoritative local schedule operations. No in-memory source of truth.
 *
 * Account policy (single active owner): only schedules owned by the currently
 * signed-in account (or the `local` bucket while signed out) stay armed on
 * AlarmManager. Other owners' rows are retained but disarmed on owner change,
 * so their reminder contents can never be shown to another account.
 */
class LocalScheduleRepository(
    private val dao: BlitzDao,
    private val driver: ScheduleDriver,
    private val permissions: LocalPermissionChecker,
    private val clock: LocalClock,
    private val ownerId: () -> String,
    private val notifier: ScheduleNotifier,
    private val calculator: RecurrenceCalculator = RecurrenceCalculator(),
    /** Shared with OccurrenceHandler so delivery and reconciliation never interleave. */
    private val mutex: Mutex = Mutex(),
) {
    private fun owner(): String = ownerId()

    private fun nowMillis(): Long = clock.now().toInstant().toEpochMilli()

    suspend fun createAlarm(
        hour: Int,
        minute: Int,
        epochDay: Long,
        label: String,
        zone: ZoneId,
    ): LocalActionResult = mutex.withLock {
        val owner = owner()
        val id = stableId(
            "alarm", owner, zone.id, epochDay.toString(), hour.toString(), minute.toString(),
        )
        create(id, owner, "ALARM", label, epochDay, hour, minute, zone, exactRequested = true)
    }

    suspend fun createReminder(
        hour: Int,
        minute: Int,
        epochDay: Long,
        label: String,
        zone: ZoneId,
    ): LocalActionResult = mutex.withLock {
        val owner = owner()
        val id = stableId(
            "reminder", owner, zone.id, epochDay.toString(), hour.toString(), minute.toString(), label,
        )
        create(
            id, owner, "REMINDER", label, epochDay, hour, minute, zone, exactRequested = false,
        )
    }

    suspend fun createRecurringAlarm(
        spec: RecurrenceSpec,
        hour: Int,
        minute: Int,
        label: String,
        zone: ZoneId,
    ): LocalActionResult = mutex.withLock {
        createRecurring("ALARM", spec, hour, minute, label, zone)
    }

    suspend fun createRecurringReminder(
        spec: RecurrenceSpec,
        hour: Int,
        minute: Int,
        label: String,
        zone: ZoneId,
    ): LocalActionResult = mutex.withLock {
        createRecurring("REMINDER", spec, hour, minute, label, zone)
    }

    suspend fun createTimer(durationMillis: Long, label: String): LocalActionResult =
        mutex.withLock {
            if (durationMillis <= 0) {
                return@withLock LocalActionResult.Failed("Timer duration must be positive.")
            }
            val owner = owner()
            val target = nowMillis() + durationMillis
            val id = stableId("timer", owner, target.toString())
            val existing = dao.ownedLocalSchedule(id, owner)
            if (existing != null && existing.status == "scheduled") {
                return@withLock LocalActionResult.Scheduled(
                    id, "Timer $label is already scheduled.", existing.exactScheduled,
                )
            }
            val entity = LocalScheduleEntity(
                id = id,
                type = "TIMER",
                label = label,
                targetEpochMillis = target,
                timezoneId = clock.zoneId().id,
                durationMillis = durationMillis,
                status = "scheduled",
                exactRequested = false,
                exactScheduled = false,
                ownerId = owner,
                createdAtMillis = nowMillis(),
                updatedAtMillis = nowMillis(),
            )
            persistAndSchedule(entity)
        }

    private suspend fun create(
        id: String,
        owner: String,
        type: String,
        label: String,
        epochDay: Long,
        hour: Int,
        minute: Int,
        zone: ZoneId,
        exactRequested: Boolean,
    ): LocalActionResult {
        val existing = dao.ownedLocalSchedule(id, owner)
        if (existing != null && existing.status in ACTIVE_STATUSES) {
            return LocalActionResult.Scheduled(
                id, "$label already exists (${existing.status}).", existing.exactScheduled,
            )
        }
        // java.time resolves DST gaps/overlaps deterministically.
        val local = ZonedDateTime.of(
            LocalDate.ofEpochDay(epochDay),
            LocalTime.of(hour, minute),
            zone,
        )
        if (!local.toInstant().isAfter(clock.now().toInstant())) {
            return LocalActionResult.Failed("That time has already passed.")
        }
        val entity = LocalScheduleEntity(
            id = id,
            type = type,
            label = label,
            targetEpochMillis = local.toInstant().toEpochMilli(),
            timezoneId = zone.id,
            status = "scheduled",
            exactRequested = exactRequested,
            exactScheduled = false,
            ownerId = owner,
            createdAtMillis = nowMillis(),
            updatedAtMillis = nowMillis(),
        )
        return persistAndSchedule(entity)
    }

    private suspend fun createRecurring(
        type: String,
        spec: RecurrenceSpec,
        hour: Int,
        minute: Int,
        label: String,
        zone: ZoneId,
    ): LocalActionResult {
        if (hour !in 0..23 || minute !in 0..59) {
            return LocalActionResult.Failed("Invalid time for a recurring schedule.")
        }
        when (spec) {
            is RecurrenceSpec.Weekly ->
                if (spec.days.isEmpty()) return LocalActionResult.Failed("Choose at least one weekday.")
            is RecurrenceSpec.Monthly ->
                if (spec.dayOfMonth !in 1..31) {
                    return LocalActionResult.Failed("Day of month must be between 1 and 31.")
                }
            RecurrenceSpec.Daily -> Unit
        }
        val owner = owner()
        val id = stableId(
            type.lowercase(), owner, zone.id, spec.kindName(),
            spec.weekdaysCsv().orEmpty(), spec.dayOfMonth()?.toString().orEmpty(),
            hour.toString(), minute.toString(),
            if (type == "REMINDER") label else "",
        )
        val existing = dao.ownedLocalSchedule(id, owner)
        if (existing != null && existing.status in ACTIVE_STATUSES) {
            return LocalActionResult.Scheduled(
                id, "$label already exists (${existing.status}).", existing.exactScheduled,
            )
        }
        val next = calculator.next(spec, hour, minute, zone, clock.now().toInstant())
            ?: return LocalActionResult.Failed("Could not compute the next occurrence.")
        val entity = LocalScheduleEntity(
            id = id,
            type = type,
            label = label,
            targetEpochMillis = next.toEpochMilli(),
            timezoneId = zone.id,
            status = "scheduled",
            exactRequested = type == "ALARM",
            exactScheduled = false,
            ownerId = owner,
            recurrenceKind = spec.kindName(),
            recurrenceWeekdays = spec.weekdaysCsv(),
            recurrenceDayOfMonth = spec.dayOfMonth(),
            recurrenceHour = hour,
            recurrenceMinute = minute,
            createdAtMillis = nowMillis(),
            updatedAtMillis = nowMillis(),
        )
        return persistAndSchedule(entity)
    }

    private suspend fun persistAndSchedule(entity: LocalScheduleEntity): LocalActionResult {
        // Persist first: process death before AlarmManager scheduling is
        // recoverable by reconcile() after boot/restart.
        dao.upsertLocalSchedule(entity)
        val outcome = driver.schedule(entity)
        if (!outcome.accepted) {
            dao.setOwnedLocalScheduleStatus(entity.id, "failed", nowMillis(), entity.ownerId)
            return LocalActionResult.Failed(
                outcome.reason ?: "Android rejected the schedule request"
            )
        }
        val exactUsed = outcome.exact && permissions.canScheduleExactAlarms()
        val stored = if (entity.exactScheduled != exactUsed) {
            entity.copy(exactScheduled = exactUsed, updatedAtMillis = nowMillis())
                .also { dao.upsertLocalSchedule(it) }
        } else {
            entity
        }
        if (!permissions.canPostNotifications()) {
            return LocalActionResult.Scheduled(
                stored.id,
                "${stored.label} was scheduled, but notifications are disabled.",
                exactUsed,
            )
        }
        val precision = if (exactUsed) "" else " (approximate timing: exact alarms not granted)"
        val recurrence = describeRecurrence(stored)?.let { " · $it" }.orEmpty()
        return LocalActionResult.Scheduled(
            stored.id,
            "${stored.label} scheduled for ${format(stored)}$recurrence$precision",
            exactUsed,
        )
    }

    suspend fun cancel(type: String, query: String?): LocalActionResult = mutex.withLock {
        val owner = owner()
        val matches = dao.activeByType(type, owner).filter { schedule ->
            query.isNullOrBlank() || schedule.label.contains(query, ignoreCase = true) ||
                schedule.targetEpochMillis.toString().contains(query) ||
                timeQueryMatches(schedule, query)
        }
        if (matches.isEmpty()) {
            return@withLock LocalActionResult.Failed("No matching $type found.")
        }
        if (matches.size > 1) {
            return@withLock LocalActionResult.NeedsClarification(
                "Multiple $type items match. Which one should I cancel?"
            )
        }
        val target = matches.first()
        driver.cancel(target)
        notifier.cancel(target.id.hashCode())
        dao.setOwnedLocalScheduleStatus(target.id, "cancelled", nowMillis(), owner)
        LocalActionResult.Cancelled(1, "Cancelled ${target.label}.")
    }

    /** Update the next occurrence without creating duplicates. */
    suspend fun updateTarget(id: String, newTargetMillis: Long): LocalActionResult =
        mutex.withLock {
            val owner = owner()
            val existing = dao.ownedLocalSchedule(id, owner)
                ?: return@withLock LocalActionResult.Failed("Schedule not found.")
            if (existing.status !in ACTIVE_STATUSES) {
                return@withLock LocalActionResult.Failed("Only active schedules can be updated.")
            }
            if (newTargetMillis <= nowMillis()) {
                return@withLock LocalActionResult.Failed("The new time must be in the future.")
            }
            driver.cancel(existing)
            val updated = existing.copy(
                targetEpochMillis = newTargetMillis,
                updatedAtMillis = nowMillis(),
            )
            dao.upsertLocalSchedule(updated)
            persistAndSchedule(updated)
        }

    suspend fun cancelById(id: String): LocalActionResult = mutex.withLock {
        val owner = owner()
        val existing = dao.ownedLocalSchedule(id, owner)
            ?: return@withLock LocalActionResult.Failed("Schedule not found.")
        if (existing.status !in ACTIVE_STATUSES) {
            return@withLock LocalActionResult.Failed("Schedule is no longer active.")
        }
        driver.cancel(existing)
        notifier.cancel(existing.id.hashCode())
        dao.setOwnedLocalScheduleStatus(id, "cancelled", nowMillis(), owner)
        LocalActionResult.Cancelled(1, "Cancelled ${existing.label}.")
    }

    suspend fun pause(id: String): LocalActionResult = mutex.withLock {
        val existing = dao.ownedLocalSchedule(id, owner())
            ?: return@withLock LocalActionResult.Failed("Schedule not found.")
        if (existing.status != "scheduled") {
            return@withLock LocalActionResult.Failed("Only active schedules can be paused.")
        }
        driver.cancel(existing)
        dao.setOwnedLocalScheduleStatus(id, "paused", nowMillis(), existing.ownerId)
        LocalActionResult.Status("Paused ${existing.label}.")
    }

    suspend fun resume(id: String): LocalActionResult = mutex.withLock {
        val existing = dao.ownedLocalSchedule(id, owner())
            ?: return@withLock LocalActionResult.Failed("Schedule not found.")
        if (existing.status != "paused") {
            return@withLock LocalActionResult.Failed("Only paused schedules can be resumed.")
        }
        var target = existing.targetEpochMillis
        if (target <= nowMillis()) {
            if (existing.isRecurring) {
                val advance = advanceRecurring(existing, clock.now().toInstant())
                    ?: return@withLock LocalActionResult.Failed("Could not compute the next occurrence.")
                target = advance.next?.toEpochMilli()
                    ?: return@withLock LocalActionResult.Failed("Could not compute the next occurrence.")
            } else {
                dao.setOwnedLocalScheduleStatus(id, "missed", nowMillis(), existing.ownerId)
                return@withLock LocalActionResult.Status("${existing.label} was missed while paused.")
            }
        }
        val resumed = existing.copy(
            status = "scheduled",
            targetEpochMillis = target,
            updatedAtMillis = nowMillis(),
        )
        persistAndSchedule(resumed)
    }

    /** Retries a schedule whose alarm was rejected, without duplicating it. */
    suspend fun retry(id: String): LocalActionResult = mutex.withLock {
        val existing = dao.ownedLocalSchedule(id, owner())
            ?: return@withLock LocalActionResult.Failed("Schedule not found.")
        if (existing.status != "failed") {
            return@withLock LocalActionResult.Failed("Only failed schedules can be retried.")
        }
        val nowInstant = clock.now().toInstant()
        val now = nowInstant.toEpochMilli()
        val target = when {
            existing.targetEpochMillis > now -> existing.targetEpochMillis
            existing.isRecurring -> advanceRecurring(existing, nowInstant)?.next?.toEpochMilli()
                ?: return@withLock LocalActionResult.Failed("Could not compute the next occurrence.")
            else -> {
                dao.setOwnedLocalScheduleStatus(id, "missed", now, existing.ownerId)
                return@withLock LocalActionResult.Status(
                    "${existing.label} has already passed and was marked missed."
                )
            }
        }
        val updated = existing.copy(
            status = "scheduled",
            targetEpochMillis = target,
            updatedAtMillis = now,
        )
        dao.upsertLocalSchedule(updated)
        persistAndSchedule(updated)
    }

    suspend fun list(type: String): LocalActionResult {        val items = dao.activeByType(type, owner())
        if (items.isEmpty()) return LocalActionResult.Listed("No active $type items.")
        val text = items.joinToString(separator = "; ") { "${it.label} at ${format(it)}" }
        return LocalActionResult.Listed(text)
    }

    suspend fun timerStatus(): LocalActionResult {
        val timers = dao.activeByType("TIMER", owner())
        if (timers.isEmpty()) return LocalActionResult.Status("No active timer.")
        val timer = timers.minBy { it.targetEpochMillis }
        val remaining = timer.targetEpochMillis - nowMillis()
        if (remaining <= 0) {
            // Do not mark it fired here: the receiver must still deliver the
            // notification when the pending alarm broadcast arrives.
            return LocalActionResult.Status("Timer ${timer.label} has finished.")
        }
        val minutes = remaining / 60_000
        val seconds = (remaining % 60_000) / 1000
        return LocalActionResult.Status("${timer.label}: ${minutes}m ${seconds}s remaining.")
    }

    suspend fun activeForOwner(): List<LocalScheduleEntity> =
        dao.activeLocalSchedulesForOwner(owner())

    suspend fun visibleForOwner(): List<LocalScheduleEntity> = dao.visibleForOwner(owner())

    suspend fun ownedSchedule(id: String): LocalScheduleEntity? =
        dao.ownedLocalSchedule(id, owner())

    /**
     * Idempotent reconciliation after boot, time/timezone change, startup,
     * sign-in/out or permission change.
     *
     * - Non-owner rows are disarmed (and their notifications cancelled) but
     *   never deleted or re-owned.
     * - Owner rows in the future are armed.
     * - Elapsed owner occurrences are handled truthfully: recurring rows jump
     *   to the next future occurrence; one-time reminders get one late delivery
     *   inside the grace window; everything else becomes missed.
     * - At most one aggregate missed notification is posted.
     */
    suspend fun reconcile(): LocalActionResult = mutex.withLock {
        val currentOwner = owner()
        val nowInstant = clock.now().toInstant()
        val now = nowInstant.toEpochMilli()
        var failures = 0
        val missedLabels = mutableListOf<String>()
        var skippedRecurring = 0

        // A summary from a previous reconciliation may belong to another
        // account; always drop it before deciding what is missed now.
        notifier.cancel(MISSED_SUMMARY_ID)
        // Cancel every notification id that may still be in the shade for a
        // non-owner, including already delivered/cancelled rows.
        dao.allLocalSchedules()
            .filter { it.ownerId != currentOwner }
            .forEach { notifier.cancel(it.id.hashCode()) }

        dao.activeLocalSchedules().forEach { schedule ->
            if (schedule.ownerId != currentOwner) {
                driver.cancel(schedule)
                return@forEach
            }
            if (schedule.targetEpochMillis > now) {
                if (!arm(schedule, now)) failures++
                return@forEach
            }
            if (schedule.isRecurring) {
                val advance = advanceRecurring(schedule, nowInstant)
                val next = advance?.next
                if (advance == null || next == null) {
                    failures++
                    return@forEach
                }
                val updated = schedule.copy(
                    targetEpochMillis = next.toEpochMilli(),
                    lastOccurrenceEpochMillis = schedule.targetEpochMillis,
                    lastOutcome = "missed",
                    missedCount = schedule.missedCount + advance.missedCount,
                    updatedAtMillis = now,
                )
                dao.upsertLocalSchedule(updated)
                if (!arm(updated, now)) failures++
                skippedRecurring += advance.missedCount
            } else {
                driver.cancel(schedule)
                val withinGrace = schedule.type == "REMINDER" &&
                    now - schedule.targetEpochMillis <= REMINDER_GRACE_MILLIS
                val shown = withinGrace && notifier.show(
                    schedule.label,
                    "Reminder (was due ${format(schedule)})",
                    schedule.id.hashCode(),
                )
                // A blocked reminder is distinguishable from one that simply
                // elapsed: lastOutcome = blocked.
                val outcome = when {
                    shown -> "posted"
                    withinGrace -> "blocked"
                    else -> "missed"
                }
                dao.upsertLocalSchedule(
                    schedule.copy(
                        status = if (shown) "delivered" else "missed",
                        lastOccurrenceEpochMillis = schedule.targetEpochMillis,
                        lastOutcome = outcome,
                        updatedAtMillis = now,
                    )
                )
                if (!shown) missedLabels += schedule.label
            }
        }

        val totalMissed = missedLabels.size + skippedRecurring
        if (totalMissed > 0 && permissions.canPostNotifications()) {
            val listed = missedLabels.take(3).joinToString(", ")
            val more = if (totalMissed > 3) " and more" else ""
            notifier.show(
                "BLITZ schedules missed",
                "$totalMissed occurrence(s) were missed while BLITZ was unavailable" +
                    if (listed.isNotBlank()) ": $listed$more" else ".",
                MISSED_SUMMARY_ID,
            )
        }
        if (failures > 0) {
            LocalActionResult.Failed("Could not re-arm $failures schedule(s).")
        } else {
            LocalActionResult.Status("Local schedules reconciled.")
        }
    }

    private suspend fun arm(schedule: LocalScheduleEntity, now: Long): Boolean {
        val outcome = driver.schedule(schedule)
        if (!outcome.accepted) return false
        val exact = outcome.exact && permissions.canScheduleExactAlarms()
        if (exact != schedule.exactScheduled) {
            dao.upsertLocalSchedule(schedule.copy(exactScheduled = exact, updatedAtMillis = now))
        }
        return true
    }

    private fun advanceRecurring(
        entity: LocalScheduleEntity,
        now: Instant,
    ): RecurrenceCalculator.AdvanceResult? {
        val spec = entity.recurrenceSpec() ?: return null
        val hour = entity.recurrenceHour ?: return null
        val minute = entity.recurrenceMinute ?: return null
        val zone = runCatching { ZoneId.of(entity.timezoneId) }.getOrNull() ?: return null
        return calculator.advance(
            spec, hour, minute, zone, Instant.ofEpochMilli(entity.targetEpochMillis), now,
        )
    }

    private fun timeQueryMatches(entity: LocalScheduleEntity, query: String): Boolean {
        val time = Instant.ofEpochMilli(entity.targetEpochMillis)
            .atZone(ZoneId.of(entity.timezoneId))
            .format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))
        val normalized = query.trim().split(":").let { parts ->
            if (parts.size == 2) {
                "${parts[0].padStart(2, '0')}:${parts[1].padStart(2, '0')}"
            } else query.trim()
        }
        return time == normalized
    }

    private fun format(entity: LocalScheduleEntity): String =
        Instant.ofEpochMilli(entity.targetEpochMillis)
            .atZone(ZoneId.of(entity.timezoneId))
            .format(java.time.format.DateTimeFormatter.ofPattern("EEE d MMM HH:mm"))

    private fun stableId(vararg parts: String): String =
        UUID.nameUUIDFromBytes(parts.joinToString("|").toByteArray()).toString()

    private companion object {
        val ACTIVE_STATUSES = setOf("scheduled", "paused")
        const val REMINDER_GRACE_MILLIS = 30 * 60_000L
        const val MISSED_SUMMARY_ID = 0x0B11
    }
}
