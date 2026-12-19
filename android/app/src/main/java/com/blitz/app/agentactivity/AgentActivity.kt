package com.blitz.app.agentactivity

import com.blitz.app.data.model.AppNotification
import com.blitz.app.data.model.Approval
import com.blitz.app.data.model.Workflow

enum class AgentEventKind { INFO, ACTIVE, APPROVAL, ERROR }

/** One real activity row. `detail` is redacted and bounded. */
data class AgentActivityEvent(
    val id: String,
    val kind: AgentEventKind,
    val title: String,
    val detail: String = "",
    val source: String = "cloud",
)

/**
 * Maps authoritative backend records to terminal rows.
 *
 * Rules: notification bodies are never shown (only their trusted title);
 * workflow/approval text is redacted and truncated; ids make rows deduplicable.
 * Nothing is synthesized when there is no data.
 */
object AgentActivityMapper {
    private const val MAX_DETAIL = 120

    private val BEARER = Regex("(?i)bearer\\s+[A-Za-z0-9._-]+")
    private val API_KEY = Regex("\\bsk-[A-Za-z0-9_-]{8,}\\b")
    private val JWT = Regex("\\beyJ[A-Za-z0-9_-]{8,}\\.[A-Za-z0-9_-]{8,}\\.[A-Za-z0-9_-]{8,}\\b")

    fun redact(value: String): String {
        var text = value.replace(BEARER, "bearer [redacted]")
        text = text.replace(API_KEY, "[redacted]")
        text = text.replace(JWT, "[redacted]")
        return text.replace(Regex("\\s+"), " ").trim().take(MAX_DETAIL)
    }

    fun fromWorkflows(items: List<Workflow>): List<AgentActivityEvent> =
        items.map { workflow ->
            val kind = when (workflow.status) {
                "failed" -> AgentEventKind.ERROR
                "running", "pending" -> AgentEventKind.ACTIVE
                "waiting_approval" -> AgentEventKind.APPROVAL
                else -> AgentEventKind.INFO
            }
            AgentActivityEvent(
                id = "workflow:${workflow.id}:${workflow.status}",
                kind = kind,
                title = "Workflow ${workflow.status.replace('_', ' ')}",
                detail = redact(workflow.title.ifBlank { workflow.id.take(8) }),
                source = "workflow",
            )
        }

    fun fromApprovals(items: List<Approval>): List<AgentActivityEvent> =
        items.map { approval ->
            AgentActivityEvent(
                id = "approval:${approval.id}:${approval.status}",
                kind = AgentEventKind.APPROVAL,
                title = "Approval ${approval.status}",
                detail = redact(approval.actionSummary.ifBlank { approval.toolId }),
                source = "approval",
            )
        }

    fun fromNotifications(items: List<AppNotification>): List<AgentActivityEvent> =
        items.map { notification ->
            val kind = when (notification.type) {
                "workflow_failed", "automation_failed" -> AgentEventKind.ERROR
                "approval_required" -> AgentEventKind.APPROVAL
                else -> AgentEventKind.INFO
            }
            AgentActivityEvent(
                id = "notification:${notification.id}",
                kind = kind,
                title = redact(notification.title),
                // Body intentionally omitted: it can contain user content.
                detail = notification.type.replace('_', ' '),
                source = "notification",
            )
        }

    fun merge(
        vararg groups: List<AgentActivityEvent>,
        limit: Int = 40,
    ): List<AgentActivityEvent> {
        val seen = mutableSetOf<String>()
        val merged = mutableListOf<AgentActivityEvent>()
        for (event in groups.asSequence().flatten()) {
            if (!seen.add(event.id)) continue
            merged += event
            if (merged.size >= limit) break
        }
        return merged
    }
}
