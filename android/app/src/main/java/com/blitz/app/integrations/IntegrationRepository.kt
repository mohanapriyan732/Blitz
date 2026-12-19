package com.blitz.app.integrations

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.Integration
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Google connection lifecycle. Tokens never reach the Android client. */
interface IntegrationRepository {
    suspend fun list(): AppResult<List<Integration>>
    suspend fun authorize(): AppResult<String>
    suspend fun disconnect(id: String): AppResult<Unit>
}

class ApiIntegrationRepository(private val api: BlitzApi) : IntegrationRepository {
    override suspend fun list(): AppResult<List<Integration>> = withContext(Dispatchers.IO) {
        try {
            val response = api.integrations()
            if (!response.isSuccessful) errorFrom(response)
            else AppResult.Success(response.body() ?: emptyList())
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun authorize(): AppResult<String> = withContext(Dispatchers.IO) {
        try {
            val response = api.authorizeGoogle()
            if (!response.isSuccessful) {
                errorFrom(response)
            } else {
                val body = response.body() ?: return@withContext AppResult.Failure("Empty response")
                AppResult.Success(body.authorizationUrl)
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun disconnect(id: String): AppResult<Unit> = withContext(Dispatchers.IO) {
        try {
            val response = api.disconnectIntegration(id)
            if (!response.isSuccessful) errorFrom(response) else AppResult.Success(Unit)
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }
}
