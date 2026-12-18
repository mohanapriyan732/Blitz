package com.blitz.app.devicecommands

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.blitz.app.BlitzApplication
import com.blitz.app.core.AppResult
import java.util.concurrent.TimeUnit

/** Bounded, battery-conscious command poll. No permanent background service. */
class CommandPollWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as BlitzApplication).container
        val deviceId = container.session.deviceId() ?: return Result.success()
        return when (val result = container.deviceCommands.poll(deviceId)) {
            is AppResult.Success -> {
                result.value.take(5).forEach { command ->
                    container.deviceCommands.execute(deviceId, command)
                }
                Result.success()
            }
            is AppResult.Failure -> Result.retry()
        }
    }

    companion object {
        private const val NAME = "blitz_command_poll"

        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<CommandPollWorker>(15, TimeUnit.MINUTES)
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                request,
            )
        }

        fun cancel(context: Context) = WorkManager.getInstance(context).cancelUniqueWork(NAME)
    }
}
