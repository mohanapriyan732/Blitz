package com.blitz.app.push

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.AppNotification
import com.blitz.app.notifications.NotificationRepository

/** Notification rendering boundary (Android implementation; fake in tests). */
interface PushNotifier {
    fun show(notification: AppNotification): Boolean
    fun showFallback(): Boolean
}

sealed interface PushDisplayResult {
    data object Displayed : PushDisplayResult
    data object Duplicate : PushDisplayResult
    data object Unavailable : PushDisplayResult
    data object Retry : PushDisplayResult
}

/**
 * Fetches the authoritative notification and displays it at most once.
 * Push payloads never supply title, body or action instructions.
 */
class PushDisplayHandler(
    private val notifications: NotificationRepository,
    private val notifier: PushNotifier,
    private val dedupe: PushDeduplicator = PushDeduplicator(),
) {
    suspend fun handle(notificationId: String): PushDisplayResult {
        if (dedupe.isHandled(notificationId)) return PushDisplayResult.Duplicate
        return when (val result = notifications.get(notificationId)) {
            is AppResult.Success -> {
                notifier.show(result.value)
                dedupe.markHandled(notificationId)
                PushDisplayResult.Displayed
            }
            is AppResult.Failure -> when (result.code) {
                // Missing, deleted or unauthorized: show only a generic entry
                // point, never content from the push payload.
                "NOT_FOUND", "UNAUTHORIZED", "FORBIDDEN" -> {
                    notifier.showFallback()
                    dedupe.markHandled(notificationId)
                    PushDisplayResult.Unavailable
                }
                else -> PushDisplayResult.Retry
            }
        }
    }
}
