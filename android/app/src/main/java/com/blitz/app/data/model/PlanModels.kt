package com.blitz.app.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

@Serializable
data class PlanStep(
    val sequence: Int,
    @SerialName("tool_id") val toolId: String,
    @SerialName("tool_version") val toolVersion: String = "",
    val arguments: Map<String, JsonElement> = emptyMap(),
    @SerialName("argument_hash") val argumentHash: String = "",
    @SerialName("depends_on") val dependsOn: List<Int> = emptyList(),
    @SerialName("requires_approval") val requiresApproval: Boolean = false,
    val reason: String = "",
)

@Serializable
data class PlanPreview(
    val feasible: Boolean = false,
    val goal: String = "",
    val explanation: String = "",
    val steps: List<PlanStep> = emptyList(),
    val intent: String = "",
    val constraints: List<String> = emptyList(),
    @SerialName("risk_level") val riskLevel: String = "low",
    @SerialName("approval_steps") val approvalSteps: List<Int> = emptyList(),
    @SerialName("needs_clarification") val needsClarification: Boolean = false,
    val questions: List<String> = emptyList(),
)

@Serializable
data class PlanDraft(
    val id: String,
    val status: String,
    val request: String = "",
    val plan: PlanPreview = PlanPreview(),
    val questions: List<String> = emptyList(),
    val answers: List<String> = emptyList(),
    @SerialName("workflow_id") val workflowId: String? = null,
    @SerialName("created_at") val createdAt: String = "",
    @SerialName("updated_at") val updatedAt: String = "",
)

@Serializable
data class PlanExecution(
    @SerialName("workflow_id") val workflowId: String,
    val execution: WorkflowExecution,
)

@Serializable
data class PlanPreviewRequest(val instruction: String)

@Serializable
data class PlanClarifyRequest(val answers: List<String>)
