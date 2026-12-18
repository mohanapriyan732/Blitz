package com.blitz.app.local

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/** Handles an exact/inexact alarm, shows a local notification and records firing. */
class LocalScheduleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != AndroidScheduleDriver.ACTION_LOCAL_SCHEDULE) return
        val id = intent.getStringExtra(AndroidScheduleDriver.EXTRA_SCHEDULE_ID) ?: return
        val pending = goAsync()
        scope.launch {
            try {
                val app = context.applicationContext as com.blitz.app.BlitzApplication
                val schedule = app.container.database.dao().localSchedule(id)
                if (schedule != null && schedule.status == "scheduled") {
                    app.container.localNotifier.show(
                        schedule.label,
                        "BLITZ schedule is due",
                        schedule.id.hashCode(),
                    )
                    app.container.database.dao().setLocalScheduleStatus(
                        id, "fired", System.currentTimeMillis()
                    )
                }
            } finally {
                pending.finish()
            }
        }
    }

    private companion object {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    }
}
