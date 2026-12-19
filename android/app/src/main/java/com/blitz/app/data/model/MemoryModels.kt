package com.blitz.app.data.model

import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.json.JsonElement

@Serializable
data class Memory(
    val id: String,
    val kind: String,
    val content: String,
    val importance: Int = 3,
    val confidence: Double? = null,
    val source: String = "",
    val origin: String = "explicit",
    val metadata: Map<String, JsonElement> = emptyMap(),
    @SerialName("last_accessed_at") val lastAccessedAt: String? = null,
    @SerialName("archived_at") val archivedAt: String? = null,
    @SerialName("expires_at") val expiresAt: String? = null,
    @SerialName("review_at") val reviewAt: String? = null,
    @SerialName("created_at") val createdAt: String = "",
    @SerialName("updated_at") val updatedAt: String = "",
)

@OptIn(ExperimentalSerializationApi::class)
@Serializable
data class MemoryUpdate(
    @EncodeDefault(EncodeDefault.Mode.NEVER) val kind: String? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER) val content: String? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER) val importance: Int? = null,
)

@Serializable
data class MemoryPreferences(
    @SerialName("auto_extraction") val autoExtraction: Boolean = true,
    @SerialName("updated_at") val updatedAt: String = "",
)

@Serializable
data class MemoryPreferencesUpdate(
    @SerialName("auto_extraction") val autoExtraction: Boolean,
)

@Serializable
data class MemoryClearResult(val deleted: Int = 0)
