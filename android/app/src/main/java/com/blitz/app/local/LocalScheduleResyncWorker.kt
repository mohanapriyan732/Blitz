package com.blitz.app.local

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.blitz.app.BlitzApplication

/** Reconciles Room state with Android AlarmManager after OS events. */
class LocalScheduleResyncWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = try {
        val container = (applicationContext as BlitzApplication).container
        val active = container.database.dao().activeLocalSchedules()
        when (container.localSchedules.reconcile(active)) {
            is LocalActionResult.Failed -> Result.retry()
            else -> Result.success()
        }
    } catch (exc: Exception) {
        Result.retry()
    }

    companion object {
        const val NAME = "blitz_local_schedule_resync"
    }
}
