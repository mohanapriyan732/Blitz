package com.blitz.app.devicecommands

import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive

/** Pure validation of the tiny device-command allowlist (unit-testable). */
object CommandValidator {
    fun isSupported(toolId: String) = toolId == "device.notification.show"

    fun isFresh(expiresAt: String, nowMillis: Long = System.currentTimeMillis()): Boolean =
        runCatching { java.time.Instant.parse(expiresAt).toEpochMilli() > nowMillis }
            .getOrDefault(false)

    fun titleOf(payload: Map<String, JsonElement>): String =
        (payload["title"] as? JsonPrimitive)?.takeIf { it.isString }?.content.orEmpty()

    fun bodyOf(payload: Map<String, JsonElement>): String =
        (payload["body"] as? JsonPrimitive)?.takeIf { it.isString }?.content.orEmpty()
}
