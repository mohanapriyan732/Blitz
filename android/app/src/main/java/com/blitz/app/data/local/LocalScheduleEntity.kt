package com.blitz.app.data.local

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

@Entity(
    tableName = "local_schedules",
    indices = [
        Index(value = ["targetEpochMillis"]),
        Index(value = ["ownerId"]),
    ],
)
data class LocalScheduleEntity(
    @PrimaryKey val id: String,
    val type: String,           // ALARM | TIMER | REMINDER
    val label: String,
    /** Next occurrence (or the only occurrence for one-time schedules), UTC millis. */
    val targetEpochMillis: Long,
    val timezoneId: String,
    val durationMillis: Long? = null,
    // scheduled | paused | delivered | missed | failed | cancelled
    val status: String = "scheduled",
    val exactRequested: Boolean = false,
    val exactScheduled: Boolean = false,
    val ownerId: String = "local",
    // NONE | DAILY | WEEKLY | MONTHLY
    @ColumnInfo(defaultValue = "NONE")
    val recurrenceKind: String = "NONE",
    /** Comma-separated ISO day numbers for WEEKLY, e.g. "1,3,5". */
    val recurrenceWeekdays: String? = null,
    val recurrenceDayOfMonth: Int? = null,
    val recurrenceHour: Int? = null,
    val recurrenceMinute: Int? = null,
    val lastOccurrenceEpochMillis: Long? = null,
    // posted | blocked | missed. "posted" never means the user saw it.
    val lastOutcome: String? = null,
    @ColumnInfo(defaultValue = "0")
    val missedCount: Int = 0,
    val createdAtMillis: Long = System.currentTimeMillis(),
    val updatedAtMillis: Long = System.currentTimeMillis(),
) {
    val isRecurring: Boolean get() = recurrenceKind != "NONE"
}
