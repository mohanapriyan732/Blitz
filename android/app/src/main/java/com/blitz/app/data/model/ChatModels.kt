package com.blitz.app.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class ApiErrorDetail(
    val code: String = "INTERNAL_ERROR",
    val message: String = "Request failed",
)

@Serializable
data class ApiErrorResponse(val error: ApiErrorDetail = ApiErrorDetail())

@Serializable
data class Profile(
    val displayName: String = "",
    val timezone: String = "UTC",
    val locale: String = "en",
    val preferences: Map<String, kotlinx.serialization.json.JsonElement> = emptyMap(),
    @SerialName("daily_ai_request_limit") val dailyAiRequestLimit: Int? = null,
)

@Serializable
data class Me(
    @SerialName("user_id") val userId: String,
    val email: String? = null,
    val role: String = "authenticated",
    val profile: Profile = Profile(),
)

@Serializable
data class Device(
    val id: String,
    @SerialName("device_name") val deviceName: String,
    val platform: String,
    @SerialName("is_active") val isActive: Boolean = true,
    @SerialName("android_sdk") val androidSdk: Int? = null,
)

@Serializable
data class DeviceCreate(
    @SerialName("device_name") val deviceName: String,
    val platform: String = "android",
    @SerialName("app_version") val appVersion: String? = null,
    @SerialName("android_sdk") val androidSdk: Int? = null,
    val timezone: String? = null,
)

@Serializable
data class Conversation(
    val id: String,
    val title: String = "",
    @SerialName("last_message_at") val lastMessageAt: String? = null,
    @SerialName("archived_at") val archivedAt: String? = null,
)

@Serializable
data class Message(
    val id: String,
    @SerialName("conversation_id") val conversationId: String,
    val role: String,
    val content: String,
    @SerialName("client_message_id") val clientMessageId: String? = null,
    val provider: String? = null,
    val model: String? = null,
    @SerialName("reply_to_message_id") val replyToMessageId: String? = null,
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class Page<T>(
    val items: List<T> = emptyList(),
    val limit: Int = 50,
    val offset: Int = 0,
    @SerialName("has_more") val hasMore: Boolean = false,
)

@Serializable
data class Usage(
    @SerialName("input_tokens") val inputTokens: Int? = null,
    @SerialName("output_tokens") val outputTokens: Int? = null,
)

@Serializable
data class ChatResponse(
    @SerialName("user_message") val userMessage: Message,
    @SerialName("assistant_message") val assistantMessage: Message,
    val provider: String = "",
    val model: String = "",
    val intent: String? = null,
    val usage: Usage = Usage(),
    val replayed: Boolean = false,
)

@Serializable
data class StreamStart(
    @SerialName("conversation_id") val conversationId: String,
    @SerialName("user_message_id") val userMessageId: String,
)

@Serializable
data class StreamDelta(val text: String = "")

@Serializable
data class StreamDone(
    @SerialName("assistant_message") val assistantMessage: Message,
    val provider: String = "",
    val model: String = "",
    val usage: Usage = Usage(),
)

@Serializable
data class StreamError(val code: String = "", val message: String = "")
