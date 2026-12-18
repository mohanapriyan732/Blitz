package com.blitz.app.local

import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.LocalScheduleEntity
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZonedDateTime
import java.util.UUID

/** Room-authoritative local schedule operations. No in-memory source of truth. */
class LocalScheduleRepository(
    private val dao: BlitzDao,
    private val driver: ScheduleDriver,
    private val permissions: LocalPermissionChecker,
    private val clock: LocalClock,
    private val ownerId: () -> String,
) {
    private fun owner(): String = ownerId()

    private fun nowMillis(): Long = clock.now().toInstant().toEpochMilli()

    suspend fun createAlarm(
        hour: Int,
        minute: Int,
        epochDay: Long,
        label: String,
        zone: java.time.ZoneId,
    ): LocalActionResult {
        val owner = owner()
        val id = stableId(
            "alarm", owner, zone.id, epochDay.toString(), hour.toString(), minute.toString(),
        )
        return create(id, owner, "ALARM", label, epochDay, hour, minute, zone, exactRequested = true)
    }

    suspend fun createReminder(
        hour: Int,
        minute: Int,
        epochDay: Long,
        label: String,
        zone: java.time.ZoneId,
    ): LocalActionResult {
        val owner = owner()
        val id = stableId(
            "reminder", owner, zone.id, epochDay.toString(), hour.toString(), minute.toString(), label,
        )
        return create(
            id, owner, "REMINDER", label, epochDay, hour, minute, zone, exactRequested = false,
        )
    }

    suspend fun createTimer(durationMillis: Long, label: String): LocalActionResult {
        if (durationMillis <= 0) {
            return LocalActionResult.Failed("Timer duration must be positive.")
        }
        val owner = owner()
        val target = nowMillis() + durationMillis
        val id = stableId("timer", owner, target.toString())
        val existing = dao.ownedLocalSchedule(id, owner)
        if (existing != null && existing.status == "scheduled") {
            return LocalActionResult.Scheduled(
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
        return persistAndSchedule(entity)
    }

    private suspend fun create(
        id: String,
        owner: String,
        type: String,
        label: String,
        epochDay: Long,
        hour: Int,
        minute: Int,
        zone: java.time.ZoneId,
        exactRequested: Boolean,
    ): LocalActionResult {
        val existing = dao.ownedLocalSchedule(id, owner)
        if (existing != null && existing.status == "scheduled") {
            return LocalActionResult.Scheduled(
                id, "$label is already scheduled.", existing.exactScheduled,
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
        if (entity.exactScheduled != exactUsed) {
            dao.upsertLocalSchedule(
                entity.copy(exactScheduled = exactUsed, updatedAtMillis = nowMillis())
            )
        }
        if (!permissions.canPostNotifications()) {
            return LocalActionResult.Scheduled(
                entity.id,
                "${entity.label} was scheduled, but notifications are disabled.",
                exactUsed,
            )
        }
        val precision = if (exactUsed) "" else " (approximate timing: exact alarms not granted)"
        return LocalActionResult.Scheduled(
            entity.id,
            "${entity.label} scheduled for ${format(entity)}$precision",
            exactUsed,
        )
    }

    suspend fun cancel(type: String, query: String?): LocalActionResult {
        val owner = owner()
        val matches = dao.activeByType(type, owner).filter { schedule ->
            query.isNullOrBlank() || schedule.label.contains(query, ignoreCase = true) ||
                schedule.targetEpochMillis.toString().contains(query) ||
                timeQueryMatches(schedule, query)
        }
        if (matches.isEmpty()) {
            return LocalActionResult.Failed("No matching $type found.")
        }
        if (matches.size > 1) {
            return LocalActionResult.NeedsClarification(
                "Multiple $type items match. Which one should I cancel?"
            )
        }
        val target = matches.first()
        driver.cancel(target)
        dao.setOwnedLocalScheduleStatus(target.id, "cancelled", nowMillis(), owner)
        return LocalActionResult.Cancelled(1, "Cancelled ${target.label}.")
    }

    /** Update the target of a persisted schedule without creating duplicates. */
    suspend fun updateTarget(id: String, newTargetMillis: Long): LocalActionResult {
        val owner = owner()
        val existing = dao.ownedLocalSchedule(id, owner)
            ?: return LocalActionResult.Failed("Schedule not found.")
        if (existing.status != "scheduled") {
            return LocalActionResult.Failed("Only active schedules can be updated.")
        }
        if (newTargetMillis <= nowMillis()) {
            return LocalActionResult.Failed("The new time must be in the future.")
        }
        driver.cancel(existing)
        val updated = existing.copy(
            targetEpochMillis = newTargetMillis,
            updatedAtMillis = nowMillis(),
        )
        dao.upsertLocalSchedule(updated)
        return persistAndSchedule(updated)
    }

    suspend fun cancelById(id: String): LocalActionResult {
        val owner = owner()
        val existing = dao.ownedLocalSchedule(id, owner)
            ?: return LocalActionResult.Failed("Schedule not found.")
        if (existing.status != "scheduled") {
            return LocalActionResult.Failed("Schedule is no longer active.")
        }
        driver.cancel(existing)
        dao.setOwnedLocalScheduleStatus(id, "cancelled", nowMillis(), owner)
        return LocalActionResult.Cancelled(1, "Cancelled ${existing.label}.")
    }

    suspend fun list(type: String): LocalActionResult {
        val items = dao.activeByType(type, owner())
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

    suspend fun ownedSchedule(id: String): LocalScheduleEntity? =
        dao.ownedLocalSchedule(id, owner())

    /** Re-arms every persisted active schedule (boot, timezone or time change). */
    suspend fun reconcile(actives: List<LocalScheduleEntity>? = null): LocalActionResult {
        // Resync is device-level: every owner's alarms must survive boot/time changes.
        val schedules = actives ?: dao.activeLocalSchedules()
        val now = nowMillis()
        val failed = mutableListOf<String>()
        schedules.filter { it.targetEpochMillis > now }.forEach { entity ->
            val outcome = driver.schedule(entity)
            if (outcome.accepted) {
                val exactUsed = outcome.exact && permissions.canScheduleExactAlarms()
                if (entity.exactScheduled != exactUsed) {
                    dao.upsertLocalSchedule(
                        entity.copy(exactScheduled = exactUsed, updatedAtMillis = now)
                    )
                }
            } else {
                failed.add(entity.label)
            }
        }
        schedules.filter { it.targetEpochMillis <= now }
            .forEach { dao.setLocalScheduleStatus(it.id, "fired", now) }
        if (failed.isNotEmpty()) {
            return LocalActionResult.Failed(
                "Could not re-arm ${failed.size} schedule(s): ${failed.joinToString(", ")}"
            )
        }
        return LocalActionResult.Status("Local schedules reconciled.")
    }

    private fun timeQueryMatches(entity: LocalScheduleEntity, query: String): Boolean {
        val time = java.time.Instant.ofEpochMilli(entity.targetEpochMillis)
            .atZone(java.time.ZoneId.of(entity.timezoneId))
            .format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))
        val normalized = query.trim().split(":").let { parts ->
            if (parts.size == 2) {
                "${parts[0].padStart(2, '0')}:${parts[1].padStart(2, '0')}"
            } else query.trim()
        }
        return time == normalized
    }

    private fun format(entity: LocalScheduleEntity): String =
        java.time.Instant.ofEpochMilli(entity.targetEpochMillis)
            .atZone(java.time.ZoneId.of(entity.timezoneId))
            .format(java.time.format.DateTimeFormatter.ofPattern("EEE d MMM HH:mm"))

    private fun stableId(vararg parts: String): String =
        UUID.nameUUIDFromBytes(parts.joinToString("|").toByteArray()).toString()
}
