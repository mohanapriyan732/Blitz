package com.blitz.app.push

import com.blitz.app.core.AppResult
import com.blitz.app.notifications.NotificationRepository

/**
 * Maps a validated deep link to an existing screen after fetching authoritative
 * data. For notification links the backend decides what the notification refers
 * to; the link itself carries no access.
 */
class DeepLinkRouter(private val notifications: NotificationRepository) {
    suspend fun route(target: DeepLinkTarget): String = when (target) {
        DeepLinkTarget.NotificationCentre -> ROUTE_NOTIFICATIONS
        DeepLinkTarget.Integrations -> ROUTE_INTEGRATIONS
        is DeepLinkTarget.Approval -> ROUTE_APPROVALS
        is DeepLinkTarget.Workflow -> ROUTE_ACTIVITY
        is DeepLinkTarget.Notification -> when (val result = notifications.get(target.id)) {
            is AppResult.Success -> {
                // Best effort: opening a notification marks it read.
                notifications.markRead(target.id)
                when {
                    result.value.approvalId != null -> ROUTE_APPROVALS
                    result.value.workflowExecutionId != null -> ROUTE_ACTIVITY
                    else -> ROUTE_NOTIFICATIONS
                }
            }
            // Missing, deleted or unauthorized resources never open a detail
            // screen; the notification centre is the safe destination.
            is AppResult.Failure -> ROUTE_NOTIFICATIONS
        }
    }

    companion object {
        const val ROUTE_ASSISTANT = "assistant"
        const val ROUTE_ACTIVITY = "activity"
        const val ROUTE_APPROVALS = "approvals"
        const val ROUTE_NOTIFICATIONS = "notifications"
        const val ROUTE_INTEGRATIONS = "integrations"
    }
}
