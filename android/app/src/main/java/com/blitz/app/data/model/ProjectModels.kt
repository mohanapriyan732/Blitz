package com.blitz.app.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class ProjectSummary(
    @SerialName("total_tasks") val totalTasks: Int = 0,
    @SerialName("completed_tasks") val completedTasks: Int = 0,
    @SerialName("running_tasks") val runningTasks: Int = 0,
    @SerialName("blocked_tasks") val blockedTasks: Int = 0,
    @SerialName("failed_tasks") val failedTasks: Int = 0,
    @SerialName("waiting_tasks") val waitingTasks: Int = 0,
    @SerialName("pending_tasks") val pendingTasks: Int = 0,
    @SerialName("progress_percent") val progressPercent: Int = 0,
    @SerialName("next_task") val nextTask: String? = null,
)

@Serializable
data class ProjectTask(
    val id: String,
    @SerialName("milestone_id") val milestoneId: String? = null,
    val title: String,
    val description: String = "",
    val kind: String = "manual",
    val status: String = "pending",
    @SerialName("depends_on") val dependsOn: List<String> = emptyList(),
    @SerialName("agent_run_id") val agentRunId: String? = null,
    @SerialName("workflow_id") val workflowId: String? = null,
    @SerialName("requires_approval") val requiresApproval: Boolean = false,
    @SerialName("approved_at") val approvedAt: String? = null,
    @SerialName("attempt_count") val attemptCount: Int = 0,
    @SerialName("max_attempts") val maxAttempts: Int = 3,
    @SerialName("last_error") val lastError: String? = null,
    @SerialName("completion_note") val completionNote: String? = null,
    @SerialName("completed_at") val completedAt: String? = null,
    @SerialName("created_at") val createdAt: String = "",
    @SerialName("updated_at") val updatedAt: String = "",
)

@Serializable
data class ProjectMilestone(
    val id: String,
    val title: String,
    val sequence: Int = 0,
    val status: String = "pending",
    @SerialName("completion_criteria") val completionCriteria: String = "",
    @SerialName("completed_at") val completedAt: String? = null,
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class ProjectEvent(
    val id: String,
    val kind: String,
    val actor: String = "system",
    @SerialName("task_id") val taskId: String? = null,
    val detail: String = "",
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class Project(
    val id: String,
    val title: String,
    val goal: String = "",
    val constraints: List<String> = emptyList(),
    val status: String = "active",
    @SerialName("completion_criteria") val completionCriteria: String = "",
    @SerialName("verification_note") val verificationNote: String? = null,
    @SerialName("verified_at") val verifiedAt: String? = null,
    val summary: ProjectSummary = ProjectSummary(),
    val milestones: List<ProjectMilestone> = emptyList(),
    val tasks: List<ProjectTask> = emptyList(),
    val events: List<ProjectEvent> = emptyList(),
    @SerialName("created_at") val createdAt: String = "",
    @SerialName("updated_at") val updatedAt: String = "",
    @SerialName("finished_at") val finishedAt: String? = null,
)

@Serializable
data class ProjectCreateRequest(
    val title: String,
    val goal: String,
    val constraints: List<String> = emptyList(),
    @SerialName("completion_criteria") val completionCriteria: String = "",
)

@Serializable
data class ProjectTaskRequest(
    val title: String,
    val description: String = "",
    val kind: String = "manual",
    @SerialName("depends_on") val dependsOn: List<String> = emptyList(),
    @SerialName("requires_approval") val requiresApproval: Boolean = false,
    @SerialName("max_attempts") val maxAttempts: Int = 3,
)

@Serializable
data class ProjectTaskNote(val note: String)

@Serializable
data class ProjectVerifyRequest(val note: String)

@Serializable
data class ProjectNoteRequest(val detail: String)
