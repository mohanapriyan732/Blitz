package com.blitz.app.data.model

import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class PushTokenUpdate(
    @SerialName("fcm_token") val fcmToken: String,
)

@Serializable
data class NotificationPreferences(
    @SerialName("push_enabled") val pushEnabled: Boolean = true,
    @SerialName("workflow_completed") val workflowCompleted: Boolean = true,
    @SerialName("workflow_failed") val workflowFailed: Boolean = true,
    @SerialName("approval_required") val approvalRequired: Boolean = true,
    val automation: Boolean = true,
    @SerialName("system_alert") val systemAlert: Boolean = true,
    val proactive: Boolean = true,
    @SerialName("updated_at") val updatedAt: String = "",
)

@OptIn(ExperimentalSerializationApi::class)
@Serializable
data class NotificationPreferencesUpdate(
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("push_enabled") val pushEnabled: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("workflow_completed") val workflowCompleted: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("workflow_failed") val workflowFailed: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("approval_required") val approvalRequired: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER) val automation: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER)
    @SerialName("system_alert") val systemAlert: Boolean? = null,
    @EncodeDefault(EncodeDefault.Mode.NEVER) val proactive: Boolean? = null,
)
