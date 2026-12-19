package com.blitz.app.local

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.blitz.app.R

/** Local notifications only. No push/FCM claim. */
class LocalNotifier(private val context: Context) : ScheduleNotifier {
    private val manager = context.getSystemService(NotificationManager::class.java)

    override fun show(title: String, body: String, notificationId: Int): Boolean {
        val notifications = manager ?: return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (context.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
                android.content.pm.PackageManager.PERMISSION_GRANTED
            ) return false
        }
        val compat = NotificationManagerCompat.from(context)
        if (!compat.areNotificationsEnabled()) return false
        notifications.createNotificationChannel(
            NotificationChannel(
                CHANNEL_ID,
                "BLITZ local schedules",
                NotificationManager.IMPORTANCE_HIGH,
            )
        )
        val channel = notifications.getNotificationChannel(CHANNEL_ID)
        if (channel != null && channel.importance == NotificationManager.IMPORTANCE_NONE) {
            return false
        }
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_blitz)
            .setContentTitle(title.take(100))
            .setContentText(body.take(300))
            .setAutoCancel(true)
            .build()
        return try {
            compat.notify(notificationId, notification)
            // notify() is a submission, not proof of display. Confirm the
            // notification is actually active in the shade for our app.
            runCatching {
                notifications.activeNotifications.any { it.id == notificationId }
            }.getOrDefault(true)
        } catch (_: SecurityException) {
            false
        }
    }

    override fun cancel(notificationId: Int) {
        NotificationManagerCompat.from(context).cancel(notificationId)
    }

    companion object {
        const val CHANNEL_ID = "blitz_local_schedules"
    }
}
