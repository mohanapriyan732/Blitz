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

interface LocalPermissionChecker {
    fun canScheduleExactAlarms(): Boolean
    fun canPostNotifications(): Boolean
}
