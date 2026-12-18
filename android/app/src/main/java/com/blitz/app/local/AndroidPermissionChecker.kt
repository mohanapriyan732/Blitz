package com.blitz.app.local

import android.app.AlarmManager
import android.os.Build
import android.content.Context
import androidx.core.app.NotificationManagerCompat

class AndroidPermissionChecker(private val context: Context) : LocalPermissionChecker {
    override fun canScheduleExactAlarms(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return true
        val manager = context.getSystemService(AlarmManager::class.java) ?: return false
        return manager.canScheduleExactAlarms()
    }

    override fun canPostNotifications(): Boolean =
        NotificationManagerCompat.from(context).areNotificationsEnabled()
}
