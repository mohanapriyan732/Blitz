package com.blitz.app.local

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.blitz.app.R

/** Local notifications only. No push/FCM claim. */
class LocalNotifier(private val context: Context) {
    private val manager = context.getSystemService(NotificationManager::class.java)

    fun show(title: String, body: String, notificationId: Int = title.hashCode()): Boolean {
        if (manager == null) return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (context.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
                android.content.pm.PackageManager.PERMISSION_GRANTED
            ) return false
        }
        if (!NotificationManagerCompat.from(context).areNotificationsEnabled()) return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "BLITZ local schedules", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_blitz)
            .setContentTitle(title.take(100))
            .setContentText(body.take(300))
            .setAutoCancel(true)
            .build()
        manager.notify(notificationId, notification)
        return true
    }

    companion object {
        const val CHANNEL_ID = "blitz_local_schedules"
    }
}
