package com.blitz.app.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class WorkflowStep(
    val id: String,
    @SerialName("sequence_number") val sequenceNumber: Int,
    @SerialName("tool_id") val toolId: String,
    val status: String,
    @SerialName("requires_approval") val requiresApproval: Boolean = false,
    @SerialName("attempt_count") val attemptCount: Int = 0,
    @SerialName("max_attempts") val maxAttempts: Int = 3,
)

@Serializable
data class Workflow(
    val id: String,
    val title: String,
    val description: String = "",
    val status: String,
    val goal: String = "",
    @SerialName("step_count") val stepCount: Int = 0,
    val steps: List<WorkflowStep> = emptyList(),
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class WorkflowExecution(
    val id: String,
    @SerialName("workflow_id") val workflowId: String,
    val status: String,
    @SerialName("current_step_sequence") val currentStepSequence: Int? = null,
    @SerialName("retry_count") val retryCount: Int = 0,
    val failure: Map<String, kotlinx.serialization.json.JsonElement>? = null,
    @SerialName("started_at") val startedAt: String? = null,
    @SerialName("finished_at") val finishedAt: String? = null,
)

@Serializable
data class Approval(
    val id: String,
    @SerialName("workflow_id") val workflowId: String,
    @SerialName("workflow_execution_id") val workflowExecutionId: String,
    @SerialName("workflow_step_id") val workflowStepId: String,
    @SerialName("tool_id") val toolId: String,
    @SerialName("tool_version") val toolVersion: String,
    @SerialName("argument_hash") val argumentHash: String,
    @SerialName("action_summary") val actionSummary: String,
    val status: String,
    @SerialName("expires_at") val expiresAt: String,
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class AppNotification(
    val id: String,
    val type: String,
    val title: String,
    val body: String = "",
    @SerialName("workflow_id") val workflowId: String? = null,
    @SerialName("workflow_execution_id") val workflowExecutionId: String? = null,
    @SerialName("automation_id") val automationId: String? = null,
    @SerialName("approval_id") val approvalId: String? = null,
    @SerialName("read_at") val readAt: String? = null,
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class DeviceCommand(
    val id: String,
    @SerialName("device_id") val deviceId: String,
    @SerialName("tool_id") val toolId: String,
    @SerialName("tool_version") val toolVersion: String = "1.0.0",
    val payload: Map<String, kotlinx.serialization.json.JsonElement> = emptyMap(),
    val status: String,
    @SerialName("idempotency_key") val idempotencyKey: String,
    @SerialName("expires_at") val expiresAt: String,
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class DeviceAck(
    val result: Map<String, kotlinx.serialization.json.JsonElement>? = null,
    @SerialName("error_category") val errorCategory: String? = null,
)
