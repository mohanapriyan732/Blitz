package com.blitz.app.push

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.blitz.app.BlitzApplication

/** Durable fetch-and-display step for one push message. */
class PushDisplayWorker(context: Context, params: WorkerParameters) :
    CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val id = inputData.getString(KEY_ID) ?: return Result.failure()
        val container = (applicationContext as? BlitzApplication)?.container
            ?: return Result.success()
        return when (container.pushDisplay.handle(id)) {
            PushDisplayResult.Retry -> Result.retry()
            else -> Result.success()
        }
    }

    companion object {
        private const val KEY_ID = "notification_id"

        fun enqueue(context: Context, notificationId: String) {
            WorkManager.getInstance(context).enqueueUniqueWork(
                "blitz_push_display_$notificationId",
                ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<PushDisplayWorker>()
                    .setInputData(workDataOf(KEY_ID to notificationId))
                    .build(),
            )
        }
    }
}
