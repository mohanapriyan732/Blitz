package com.blitz.app.push

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.blitz.app.MainActivity
import com.blitz.app.R
import com.blitz.app.data.model.AppNotification

/** Displays push notifications using authoritative server content. */
class AndroidPushNotifier(private val context: Context) : PushNotifier {
    private val manager = context.getSystemService(NotificationManager::class.java)

    override fun show(notification: AppNotification): Boolean = post(
        id = notification.id.hashCode(),
        title = notification.title,
        body = notification.body,
        target = DeepLinks.uri(DeepLinkTarget.Notification(notification.id)),
    )

    override fun showFallback(): Boolean = post(
        id = FALLBACK_ID,
        title = "BLITZ",
        body = "You have a new notification.",
        target = DeepLinks.uri(DeepLinkTarget.NotificationCentre),
    )

    private fun post(id: Int, title: String, body: String, target: String): Boolean {
        val notifications = manager ?: return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
                PackageManager.PERMISSION_GRANTED
            ) return false
        }
        val compat = NotificationManagerCompat.from(context)
        if (!compat.areNotificationsEnabled()) return false
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "BLITZ updates", NotificationManager.IMPORTANCE_HIGH)
        )
        val channel = notifications.getNotificationChannel(CHANNEL_ID)
        if (channel != null && channel.importance == NotificationManager.IMPORTANCE_NONE) {
            return false
        }
        val intent = Intent(context, MainActivity::class.java)
            .setAction(Intent.ACTION_VIEW)
            .setData(Uri.parse(target))
            .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val pending = PendingIntent.getActivity(
            context,
            target.hashCode(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_blitz)
            .setContentTitle(title.take(100))
            .setContentText(body.take(300))
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        return try {
            compat.notify(id, notification)
            true
        } catch (_: SecurityException) {
            false
        }
    }

    companion object {
        const val CHANNEL_ID = "blitz_updates"
        private const val FALLBACK_ID = 0x0B12
    }
}
