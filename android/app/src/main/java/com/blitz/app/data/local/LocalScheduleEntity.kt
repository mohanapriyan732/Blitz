package com.blitz.app.data.local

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
    val targetEpochMillis: Long,
    val timezoneId: String,
    val durationMillis: Long? = null,
    val status: String = "scheduled", // scheduled | fired | cancelled | failed
    val exactRequested: Boolean = false,
    val exactScheduled: Boolean = false,
    val ownerId: String = "local",
    val createdAtMillis: Long = System.currentTimeMillis(),
    val updatedAtMillis: Long = System.currentTimeMillis(),
)
