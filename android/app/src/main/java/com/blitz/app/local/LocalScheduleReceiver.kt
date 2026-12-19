package com.blitz.app.local

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/** Handles an exact/inexact alarm broadcast; all logic lives in OccurrenceHandler. */
class LocalScheduleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != AndroidScheduleDriver.ACTION_LOCAL_SCHEDULE) return
        val id = intent.getStringExtra(AndroidScheduleDriver.EXTRA_SCHEDULE_ID) ?: return
        val occurrence = intent
            .getLongExtra(AndroidScheduleDriver.EXTRA_OCCURRENCE_MILLIS, -1L)
            .takeIf { it >= 0 }
        val pending = goAsync()
        scope.launch {
            try {
                val app = context.applicationContext as com.blitz.app.BlitzApplication
                app.container.occurrenceHandler.onAlarmFired(id, occurrence)
            } finally {
                pending.finish()
            }
        }
    }

    private companion object {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    }
}
