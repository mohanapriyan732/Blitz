package com.blitz.app.data.model

import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class ProactiveSuggestion(
    val id: String,
    val category: String,
    val title: String,
    val body: String = "",
    val reason: String = "",
    val status: String = "pending",
    @SerialName("workflow_id") val workflowId: String? = null,
    @SerialName("approval_id") val approvalId: String? = null,
    @SerialName("memory_id") val memoryId: String? = null,
    @SerialName("expires_at") val expiresAt: String? = null,
    @SerialName("notified_at") val notifiedAt: String? = null,
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class ProactivePreferences(
    val enabled: Boolean = true,
    @SerialName("calendar_suggestions") val calendarSuggestions: Boolean = true,
    @SerialName("approval_suggestions") val approvalSuggestions: Boolean = true,
    @SerialName("workflow_suggestions") val workflowSuggestions: Boolean = true,
    @SerialName("goal_suggestions") val goalSuggestions: Boolean = true,
    @SerialName("quiet_hours_start") val quietHoursStart: String? = null,
    @SerialName("quiet_hours_end") val quietHoursEnd: String? = null,
    @SerialName("max_per_day") val maxPerDay: Int = 5,
    @SerialName("updated_at") val updatedAt: String = "",
)

@OptIn(ExperimentalSerializationApi::class)
@Serializable
data class ProactivePreferencesUpdate(
    @EncodeDefault(EncodeDefault.Mode.NEVER) val enabled: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("calendar_suggestions") val calendarSuggestions: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("approval_suggestions") val approvalSuggestions: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("workflow_suggestions") val workflowSuggestions: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("goal_suggestions") val goalSuggestions: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("quiet_hours_start") val quietHoursStart: String? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("quiet_hours_end") val quietHoursEnd: String? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("max_per_day") val maxPerDay: Int? = null,
)
