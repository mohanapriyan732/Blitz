package com.blitz.app.push

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.blitz.app.BlitzApplication
import com.blitz.app.core.AppResult

/** Durable token sync: triggered by FCM rotation and after sign-in. */
class PushTokenSyncWorker(context: Context, params: WorkerParameters) :
    CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as? BlitzApplication)?.container
            ?: return Result.success()
        return when (container.pushTokens.sync()) {
            is AppResult.Failure -> Result.retry()
            is AppResult.Success -> Result.success()
        }
    }

    companion object {
        const val NAME = "blitz_push_token_sync"

        fun enqueue(context: Context) {
            WorkManager.getInstance(context).enqueueUniqueWork(
                NAME,
                ExistingWorkPolicy.REPLACE,
                OneTimeWorkRequestBuilder<PushTokenSyncWorker>().build(),
            )
        }
    }
}
