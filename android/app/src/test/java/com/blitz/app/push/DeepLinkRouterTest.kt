package com.blitz.app.push

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.AppNotification
import com.blitz.app.notifications.NotificationRepository
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DeepLinkRouterTest {
    private val id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"

    private fun notification(
        approvalId: String? = null,
        executionId: String? = null,
    ) = AppNotification(
        id = id,
        type = "approval_required",
        title = "Title",
        approvalId = approvalId,
        workflowExecutionId = executionId,
        createdAt = "2026-01-01T00:00:00Z",
    )

    @Test
    fun `approval notification routes to approvals and is marked read`() = runBlocking {
        val repo = FakeNotificationRepository(AppResult.Success(notification(approvalId = id)))
        val route = DeepLinkRouter(repo).route(DeepLinkTarget.Notification(id))
        assertEquals(DeepLinkRouter.ROUTE_APPROVALS, route)
        assertEquals(listOf(id), repo.markedRead)
    }

    @Test
    fun `workflow notification routes to activity`() = runBlocking {
        val repo = FakeNotificationRepository(AppResult.Success(notification(executionId = id)))
        assertEquals(
            DeepLinkRouter.ROUTE_ACTIVITY,
            DeepLinkRouter(repo).route(DeepLinkTarget.Notification(id)),
        )
    }

    @Test
    fun `plain notification routes to the centre`() = runBlocking {
        val repo = FakeNotificationRepository(AppResult.Success(notification()))
        assertEquals(
            DeepLinkRouter.ROUTE_NOTIFICATIONS,
            DeepLinkRouter(repo).route(DeepLinkTarget.Notification(id)),
        )
    }

    @Test
    fun `missing or unauthorized notification falls back safely`() = runBlocking {
        val repo = FakeNotificationRepository(
            AppResult.Failure("Notification not found", code = "NOT_FOUND")
        )
        assertEquals(
            DeepLinkRouter.ROUTE_NOTIFICATIONS,
            DeepLinkRouter(repo).route(DeepLinkTarget.Notification(id)),
        )
        assertTrue(repo.markedRead.isEmpty())
    }

    @Test
    fun `direct approval and workflow links map to existing screens`() = runBlocking {
        val repo = FakeNotificationRepository(AppResult.Failure("unused"))
        val router = DeepLinkRouter(repo)
        assertEquals(DeepLinkRouter.ROUTE_APPROVALS, router.route(DeepLinkTarget.Approval(id)))
        assertEquals(DeepLinkRouter.ROUTE_ACTIVITY, router.route(DeepLinkTarget.Workflow(id)))
        assertEquals(
            DeepLinkRouter.ROUTE_NOTIFICATIONS,
            router.route(DeepLinkTarget.NotificationCentre),
        )
        assertEquals(
            DeepLinkRouter.ROUTE_INTEGRATIONS,
            router.route(DeepLinkTarget.Integrations),
        )
    }
}

private class FakeNotificationRepository(
    private val result: AppResult<AppNotification>,
) : NotificationRepository {
    val markedRead = mutableListOf<String>()

    override suspend fun list(): AppResult<List<AppNotification>> = AppResult.Success(emptyList())

    override suspend fun get(id: String): AppResult<AppNotification> = result

    override suspend fun markRead(id: String): AppResult<AppNotification> {
        markedRead.add(id)
        return result
    }

    override suspend fun markAllRead(): AppResult<Int> = AppResult.Success(0)
}
