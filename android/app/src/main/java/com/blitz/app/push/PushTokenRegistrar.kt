package com.blitz.app.push

import com.blitz.app.core.AppResult

/** Minimal boundary so token registration is testable without Firebase. */
interface PushTokenApi {
    suspend fun setPushToken(deviceId: String, token: String): AppResult<Unit>
}

/**
 * Registers the current FCM token for the signed-in account's device.
 *
 * The token is never stored, logged or returned by this class. When signed out
 * (or without a device/token) it is a no-op: the token is re-synced on the next
 * sign-in, which prevents cross-account leakage.
 */
class PushTokenRegistrar(
    private val deviceId: () -> String?,
    private val hasSession: () -> Boolean,
    private val tokenProvider: suspend () -> String?,
    private val api: PushTokenApi,
) {
    suspend fun sync(): AppResult<Unit> {
        if (!hasSession()) return AppResult.Success(Unit)
        val device = deviceId() ?: return AppResult.Success(Unit)
        val token = tokenProvider() ?: return AppResult.Success(Unit)
        return api.setPushToken(device, token)
    }
}
