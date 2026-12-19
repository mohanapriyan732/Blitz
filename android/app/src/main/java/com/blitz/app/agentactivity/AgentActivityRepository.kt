package com.blitz.app.agentactivity

import com.blitz.app.core.AppResult
import com.blitz.app.notifications.NotificationRepository
import com.blitz.app.workflow.WorkflowRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Aggregates real cloud records. Each source is independent: one failing source
 * does not hide the others, and no row is invented.
 */
interface AgentActivityRepository {
    suspend fun recent(): AppResult<List<AgentActivityEvent>>
}

class CloudAgentActivityRepository(
    private val workflows: WorkflowRepository,
    private val notifications: NotificationRepository,
) : AgentActivityRepository {
    override suspend fun recent(): AppResult<List<AgentActivityEvent>> =
        withContext(Dispatchers.IO) {
            val approvals = workflows.approvals()
            val workflowList = workflows.list()
            val notificationList = notifications.list()

            val failures = listOf(approvals, workflowList, notificationList)
                .filterIsInstance<AppResult.Failure>()
            val events = AgentActivityMapper.merge(
                (approvals as? AppResult.Success)?.value
                    ?.let(AgentActivityMapper::fromApprovals) ?: emptyList(),
                (workflowList as? AppResult.Success)?.value
                    ?.let(AgentActivityMapper::fromWorkflows) ?: emptyList(),
                (notificationList as? AppResult.Success)?.value
                    ?.let(AgentActivityMapper::fromNotifications) ?: emptyList(),
            )
            if (events.isEmpty() && failures.size == 3) {
                AppResult.Failure(failures.first().message)
            } else {
                AppResult.Success(events)
            }
        }
}
