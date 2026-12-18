package com.blitz.app.local

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager

/** Re-arms persisted alarms after boot, timezone or manual clock changes. */
class LocalScheduleBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action !in setOf(
                Intent.ACTION_BOOT_COMPLETED,
                Intent.ACTION_TIMEZONE_CHANGED,
                Intent.ACTION_TIME_CHANGED,
            )
        ) return
        val request = OneTimeWorkRequestBuilder<LocalScheduleResyncWorker>().build()
        WorkManager.getInstance(context).enqueueUniqueWork(
            LocalScheduleResyncWorker.NAME,
            ExistingWorkPolicy.REPLACE,
            request,
        )
    }
}
