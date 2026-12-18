package com.blitz.app.notifications

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.AppNotification
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class NotificationRepository(private val api: BlitzApi) {
    suspend fun list(): AppResult<List<AppNotification>> = withContext(Dispatchers.IO) {
        try {
            val response = api.notifications()
            if (!response.isSuccessful) errorFrom(response)
            else AppResult.Success(response.body()?.items ?: emptyList())
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun markRead(id: String): AppResult<AppNotification> = withContext(Dispatchers.IO) {
        try {
            val response = api.markRead(id)
            if (!response.isSuccessful) errorFrom(response)
            else {
                val body = response.body() ?: return@withContext AppResult.Failure("Empty response")
                AppResult.Success(body)
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun markAllRead(): AppResult<Int> = withContext(Dispatchers.IO) {
        try {
            val response = api.markAllRead()
            if (!response.isSuccessful) errorFrom(response)
            else AppResult.Success(response.body()?.get("marked") ?: 0)
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }
}
