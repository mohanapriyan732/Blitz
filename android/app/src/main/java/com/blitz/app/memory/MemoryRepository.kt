package com.blitz.app.memory

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.Memory
import com.blitz.app.data.model.MemoryPreferences
import com.blitz.app.data.model.MemoryPreferencesUpdate
import com.blitz.app.data.model.MemoryUpdate
import com.blitz.app.data.model.Page
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Memory operations exposed by the backend. No database access from Android. */
interface MemoryRepository {
    suspend fun list(
        kind: String?,
        query: String,
        archived: Boolean,
        limit: Int = 50,
        offset: Int = 0,
    ): AppResult<Page<Memory>>

    suspend fun update(
        id: String,
        content: String,
        kind: String?,
        importance: Int?,
    ): AppResult<Memory>

    suspend fun archive(id: String): AppResult<Memory>
    suspend fun delete(id: String, permanent: Boolean): AppResult<Unit>
    suspend fun clearAll(): AppResult<Int>
    suspend fun preferences(): AppResult<MemoryPreferences>
    suspend fun setAutoExtraction(enabled: Boolean): AppResult<MemoryPreferences>
}

class ApiMemoryRepository(private val api: BlitzApi) : MemoryRepository {
    override suspend fun list(
        kind: String?,
        query: String,
        archived: Boolean,
        limit: Int,
        offset: Int,
    ): AppResult<Page<Memory>> = withContext(Dispatchers.IO) {
        try {
            val response = api.memories(
                limit = limit,
                offset = offset,
                kind = kind,
                query = query.trim().takeIf { it.isNotEmpty() },
                archived = archived,
            )
            if (!response.isSuccessful) {
                errorFrom(response)
            } else {
                AppResult.Success(response.body() ?: Page())
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun update(
        id: String,
        content: String,
        kind: String?,
        importance: Int?,
    ): AppResult<Memory> = withContext(Dispatchers.IO) {
        try {
            val response = api.updateMemory(
                id,
                MemoryUpdate(kind = kind, content = content, importance = importance),
            )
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

    override suspend fun archive(id: String): AppResult<Memory> = withContext(Dispatchers.IO) {
        try {
            val response = api.archiveMemory(id)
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

    override suspend fun delete(id: String, permanent: Boolean): AppResult<Unit> =
        withContext(Dispatchers.IO) {
            try {
                val response = if (permanent) {
                    api.permanentlyDeleteMemory(id)
                } else {
                    api.deleteMemory(id)
                }
                if (!response.isSuccessful) errorFrom(response) else AppResult.Success(Unit)
            } catch (exc: Exception) {
                AppResult.Failure(exc.message ?: "Network error")
            }
        }

    override suspend fun clearAll(): AppResult<Int> = withContext(Dispatchers.IO) {
        try {
            val response = api.clearMemories()
            if (!response.isSuccessful) {
                errorFrom(response)
            } else {
                AppResult.Success(response.body()?.deleted ?: 0)
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun preferences(): AppResult<MemoryPreferences> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.memoryPreferences()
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

    override suspend fun setAutoExtraction(enabled: Boolean): AppResult<MemoryPreferences> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.updateMemoryPreferences(MemoryPreferencesUpdate(enabled))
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
