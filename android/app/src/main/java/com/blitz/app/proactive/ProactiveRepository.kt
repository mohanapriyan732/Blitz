package com.blitz.app.proactive

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.ProactivePreferences
import com.blitz.app.data.model.ProactivePreferencesUpdate
import com.blitz.app.data.model.ProactiveSuggestion
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Suggestions are server-generated and server-authorized; they never execute actions. */
interface ProactiveRepository {
    suspend fun suggestions(status: String = "pending"): AppResult<List<ProactiveSuggestion>>
    suspend fun dismiss(id: String): AppResult<Unit>
    suspend fun preferences(): AppResult<ProactivePreferences>
    suspend fun updatePreferences(update: ProactivePreferencesUpdate): AppResult<ProactivePreferences>
}

class ApiProactiveRepository(private val api: BlitzApi) : ProactiveRepository {
    override suspend fun suggestions(status: String): AppResult<List<ProactiveSuggestion>> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.proactiveSuggestions(status = status)
                if (!response.isSuccessful) errorFrom(response)
                else AppResult.Success(response.body()?.items ?: emptyList())
            } catch (exc: Exception) {
                AppResult.Failure(exc.message ?: "Network error")
            }
        }

    override suspend fun dismiss(id: String): AppResult<Unit> = withContext(Dispatchers.IO) {
        try {
            val response = api.dismissSuggestion(id)
            if (!response.isSuccessful) errorFrom(response) else AppResult.Success(Unit)
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun preferences(): AppResult<ProactivePreferences> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.proactivePreferences()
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

    override suspend fun updatePreferences(
        update: ProactivePreferencesUpdate,
    ): AppResult<ProactivePreferences> = withContext(Dispatchers.IO) {
        try {
            val response = api.updateProactivePreferences(update)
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
