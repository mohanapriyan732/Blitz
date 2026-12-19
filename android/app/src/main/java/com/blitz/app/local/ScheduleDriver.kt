package com.blitz.app.local

import com.blitz.app.data.local.LocalScheduleEntity

data class ScheduleOutcome(
    val accepted: Boolean,
    val exact: Boolean = false,
    val reason: String? = null,
)

interface ScheduleDriver {
    fun schedule(entity: LocalScheduleEntity): ScheduleOutcome
    fun cancel(entity: LocalScheduleEntity)
    fun rescheduleAll(entities: List<LocalScheduleEntity>)
}

/** Notification boundary so delivery outcomes are testable without Android. */
interface ScheduleNotifier {
    /**
     * Submits a notification. Returns true only when the platform accepted it
     * (verified active in the shade where the API allows). It never claims the
     * user saw it.
     */
    fun show(title: String, body: String, notificationId: Int): Boolean
    fun cancel(notificationId: Int)
}

interface LocalPermissionChecker {
    fun canScheduleExactAlarms(): Boolean
    fun canPostNotifications(): Boolean
}
