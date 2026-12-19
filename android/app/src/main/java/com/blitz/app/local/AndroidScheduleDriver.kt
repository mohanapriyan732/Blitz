package com.blitz.app.local

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import com.blitz.app.data.local.LocalScheduleEntity

/** Android AlarmManager driver. All PendingIntents have stable, unique identities. */
class AndroidScheduleDriver(
    private val context: Context,
    private val permissions: LocalPermissionChecker,
) : ScheduleDriver {
    private val alarmManager = context.getSystemService(AlarmManager::class.java)

    override fun schedule(entity: LocalScheduleEntity): ScheduleOutcome {
        val manager = alarmManager
            ?: return ScheduleOutcome(false, reason = "AlarmManager unavailable")
        val pendingIntent = pendingIntentFor(entity)
        val exact = permissions.canScheduleExactAlarms()
        if (exact) {
            try {
                manager.setExactAndAllowWhileIdle(
                    AlarmManager.RTC_WAKEUP,
                    entity.targetEpochMillis,
                    pendingIntent,
                )
                return ScheduleOutcome(true, exact = true)
            } catch (_: SecurityException) {
                // Permission may be revoked between the check and the call.
                // Fall back to inexact instead of discarding the user's alarm.
            } catch (_: RuntimeException) {
                return ScheduleOutcome(false, reason = "Android rejected the alarm request")
            }
        }
        return try {
            manager.setAndAllowWhileIdle(
                AlarmManager.RTC_WAKEUP,
                entity.targetEpochMillis,
                pendingIntent,
            )
            ScheduleOutcome(true, exact = false)
        } catch (_: RuntimeException) {
            ScheduleOutcome(false, reason = "Android rejected the alarm request")
        }
    }

    override fun cancel(entity: LocalScheduleEntity) {
        val existing = existingPendingIntentFor(entity) ?: return
        alarmManager?.cancel(existing)
    }

    override fun rescheduleAll(entities: List<LocalScheduleEntity>) {
        entities.forEach { schedule(it) }
    }

    private fun baseIntent(entity: LocalScheduleEntity) =
        Intent(context, LocalScheduleReceiver::class.java)
            .setAction(ACTION_LOCAL_SCHEDULE)
            .setData(Uri.parse("blitz://schedule/${entity.id}"))
            .putExtra(EXTRA_SCHEDULE_ID, entity.id)
            .putExtra(EXTRA_OCCURRENCE_MILLIS, entity.targetEpochMillis)

    private fun pendingIntentFor(entity: LocalScheduleEntity): PendingIntent {
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        return PendingIntent.getBroadcast(
            context,
            entity.id.hashCode(),
            baseIntent(entity),
            flags,
        )
    }

    private fun existingPendingIntentFor(entity: LocalScheduleEntity): PendingIntent? {
        val flags = PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE
        return PendingIntent.getBroadcast(
            context,
            entity.id.hashCode(),
            baseIntent(entity),
            flags,
        )
    }

    companion object {
        const val ACTION_LOCAL_SCHEDULE = "com.blitz.app.LOCAL_SCHEDULE"
        const val EXTRA_SCHEDULE_ID = "schedule_id"
        const val EXTRA_OCCURRENCE_MILLIS = "occurrence_millis"
    }
}
