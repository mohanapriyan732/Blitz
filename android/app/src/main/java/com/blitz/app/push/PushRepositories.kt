package com.blitz.app.push

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.NotificationPreferences
import com.blitz.app.data.model.NotificationPreferencesUpdate
import com.blitz.app.data.model.PushTokenUpdate
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

interface NotificationPreferencesRepository {
    suspend fun get(): AppResult<NotificationPreferences>
    suspend fun update(update: NotificationPreferencesUpdate): AppResult<NotificationPreferences>
}

class ApiNotificationPreferencesRepository(
    private val api: BlitzApi,
) : NotificationPreferencesRepository {
    override suspend fun get(): AppResult<NotificationPreferences> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.notificationPreferences()
                if (!response.isSuccessful) {
                    errorFrom(response)
                } else {
                    response.body()?.let { AppResult.Success(it) }
                        ?: AppResult.Failure("Empty response")
                }
            } catch (exc: Exception) {
                AppResult.Failure(exc.message ?: "Network error")
            }
        }

    override suspend fun update(
        update: NotificationPreferencesUpdate,
    ): AppResult<NotificationPreferences> = withContext(Dispatchers.IO) {
        try {
            val response = api.updateNotificationPreferences(update)
            if (!response.isSuccessful) {
                errorFrom(response)
            } else {
                response.body()?.let { AppResult.Success(it) }
                    ?: AppResult.Failure("Empty response")
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }
}

/** Registers the FCM token through the existing device API. */
class ApiPushTokenApi(private val api: BlitzApi) : PushTokenApi {
    override suspend fun setPushToken(deviceId: String, token: String): AppResult<Unit> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.registerPushToken(deviceId, PushTokenUpdate(token))
                if (!response.isSuccessful) errorFrom(response) else AppResult.Success(Unit)
            } catch (exc: Exception) {
                AppResult.Failure(exc.message ?: "Network error")
            }
        }
}
