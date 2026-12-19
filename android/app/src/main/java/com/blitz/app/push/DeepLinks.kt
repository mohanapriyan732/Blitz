package com.blitz.app.push

import java.net.URI

/**
 * Validated in-app deep links. A link never grants access: every screen fetches
 * the resource through the authenticated, user-scoped API.
 *
 * A custom scheme is used because BLITZ has no owned HTTPS domain for Android
 * App Links; any app may send this intent, so validation and server-side
 * authorization are mandatory.
 */
sealed interface DeepLinkTarget {
    data class Notification(val id: String) : DeepLinkTarget
    data class Approval(val id: String) : DeepLinkTarget
    data class Workflow(val executionId: String) : DeepLinkTarget
    data object NotificationCentre : DeepLinkTarget
    data object Integrations : DeepLinkTarget
}

object DeepLinks {
    const val SCHEME = "blitz"
    private val UUID_PATTERN = Regex(
        "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
    )

    fun parse(raw: String?): DeepLinkTarget? {
        val uri = raw?.let { runCatching { URI(it) }.getOrNull() } ?: return null
        if (!uri.scheme.equals(SCHEME, ignoreCase = true)) return null
        val segments = uri.path.orEmpty().trim('/').split('/').filter { it.isNotBlank() }
        fun singleId(): String? = segments.singleOrNull()?.takeIf(UUID_PATTERN::matches)
        return when (uri.host?.lowercase()) {
            "notifications" -> if (segments.isEmpty()) DeepLinkTarget.NotificationCentre else null
            "integrations" -> if (segments.isEmpty()) DeepLinkTarget.Integrations else null
            "notification" -> singleId()?.let(DeepLinkTarget::Notification)
            "approval" -> singleId()?.let(DeepLinkTarget::Approval)
            "workflow" -> singleId()?.let(DeepLinkTarget::Workflow)
            else -> null
        }
    }

    fun uri(target: DeepLinkTarget): String = when (target) {
        is DeepLinkTarget.Notification -> "$SCHEME://notification/${target.id}"
        is DeepLinkTarget.Approval -> "$SCHEME://approval/${target.id}"
        is DeepLinkTarget.Workflow -> "$SCHEME://workflow/${target.executionId}"
        DeepLinkTarget.NotificationCentre -> "$SCHEME://notifications"
        DeepLinkTarget.Integrations -> "$SCHEME://integrations"
    }
}
