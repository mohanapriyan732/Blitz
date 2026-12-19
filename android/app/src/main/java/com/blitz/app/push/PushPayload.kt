package com.blitz.app.push

/**
 * FCM data messages carry only opaque metadata. The authoritative notification
 * is fetched from FastAPI before anything is displayed.
 */
data class PushMessage(val notificationId: String, val type: String?)

object PushPayloadParser {
    const val SUPPORTED_VERSION = 1
    private val UUID_PATTERN = Regex(
        "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
    )
    private val TYPE_PATTERN = Regex("^[a-z_]{1,60}$")

    fun parse(data: Map<String, String>): PushMessage? {
        if (data["v"]?.toIntOrNull() != SUPPORTED_VERSION) return null
        val id = data["notification_id"] ?: return null
        if (!UUID_PATTERN.matches(id)) return null
        val type = data["type"]?.takeIf { TYPE_PATTERN.matches(it) }
        return PushMessage(notificationId = id, type = type)
    }
}
