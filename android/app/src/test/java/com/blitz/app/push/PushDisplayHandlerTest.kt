package com.blitz.app.push

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.AppNotification
import com.blitz.app.notifications.NotificationRepository
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PushDisplayHandlerTest {
    private val id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    private val notification = AppNotification(
        id = id,
        type = "workflow_completed",
        title = "Authoritative title",
        body = "Authoritative body",
        createdAt = "2026-01-01T00:00:00Z",
    )

    @Test
    fun `authoritative content is displayed once`() = runBlocking {
        val repo = FakeRepo(AppResult.Success(notification))
        val notifier = FakePushNotifier()
        val handler = PushDisplayHandler(repo, notifier)

        assertEquals(PushDisplayResult.Displayed, handler.handle(id))
        assertEquals(PushDisplayResult.Duplicate, handler.handle(id))
        assertEquals(listOf(notification), notifier.shown)
    }

    @Test
    fun `missing notification shows only a generic fallback`() = runBlocking {
        val repo = FakeRepo(AppResult.Failure("Notification not found", code = "NOT_FOUND"))
        val notifier = FakePushNotifier()
        val handler = PushDisplayHandler(repo, notifier)

        assertEquals(PushDisplayResult.Unavailable, handler.handle(id))
        assertEquals(1, notifier.fallbacks)
        assertTrue(notifier.shown.isEmpty())
    }

    @Test
    fun `unauthorized notification shows only a generic fallback`() = runBlocking {
        val notifier = FakePushNotifier()
        val handler = PushDisplayHandler(
            FakeRepo(AppResult.Failure("Unauthorized", code = "UNAUTHORIZED")),
            notifier,
        )
        assertEquals(PushDisplayResult.Unavailable, handler.handle(id))
        assertEquals(1, notifier.fallbacks)
        assertTrue(notifier.shown.isEmpty())
    }

    @Test
    fun `transient failure retries and can still display later`() = runBlocking {
        val repo = FakeRepo(AppResult.Failure("Network error"))
        val notifier = FakePushNotifier()
        val handler = PushDisplayHandler(repo, notifier)

        assertEquals(PushDisplayResult.Retry, handler.handle(id))
        assertTrue(notifier.shown.isEmpty())

        repo.result = AppResult.Success(notification)
        assertEquals(PushDisplayResult.Displayed, handler.handle(id))
        assertEquals(1, notifier.shown.size)
    }
}

private class FakeRepo(var result: AppResult<AppNotification>) : NotificationRepository {
    override suspend fun list(): AppResult<List<AppNotification>> = AppResult.Success(emptyList())
    override suspend fun get(id: String): AppResult<AppNotification> = result
    override suspend fun markRead(id: String): AppResult<AppNotification> = result
    override suspend fun markAllRead(): AppResult<Int> = AppResult.Success(0)
}

private class FakePushNotifier : PushNotifier {
    val shown = mutableListOf<AppNotification>()
    var fallbacks = 0

    override fun show(notification: AppNotification): Boolean {
        shown.add(notification)
        return true
    }

    override fun showFallback(): Boolean {
        fallbacks++
        return true
    }
}
