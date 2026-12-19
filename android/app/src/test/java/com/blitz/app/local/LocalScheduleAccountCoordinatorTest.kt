package com.blitz.app.local

import com.blitz.app.auth.SessionState
import com.blitz.app.data.local.LocalScheduleEntity
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

@OptIn(ExperimentalCoroutinesApi::class)
class LocalScheduleAccountCoordinatorTest {
    private val zone = ZoneId.of("UTC")
    private val clock = MutableLocalClock(
        ZonedDateTime.of(LocalDate.of(2026, 12, 18), LocalTime.of(10, 0), zone)
    )
    private val dao = FakeScheduleDao()
    private val driver = FakeScheduleDriver()
    private val notifier = FakeNotifier()
    private val permissions = object : LocalPermissionChecker {
        override fun canScheduleExactAlarms() = true
        override fun canPostNotifications() = true
    }
    private val future = clock.current.toInstant().toEpochMilli() + 3_600_000

    private fun row(id: String, ownerId: String) = LocalScheduleEntity(
        id = id,
        type = "REMINDER",
        label = "Secret $id",
        targetEpochMillis = future,
        timezoneId = zone.id,
        ownerId = ownerId,
    )

    private fun TestScope.coordinator(flow: MutableStateFlow<SessionState>): Pair<LocalScheduleAccountCoordinator, kotlinx.coroutines.Job> {
        val repository = LocalScheduleRepository(
            dao, driver, permissions, clock,
            ownerId = { LocalScheduleAccountCoordinator.ownerOf(flow.value) },
            notifier = notifier,
        )
        val coordinator = LocalScheduleAccountCoordinator(flow, repository, this)
        return coordinator to coordinator.start()
    }

    @Test
    fun `switching from account A to B disarms A and arms B`() = runTest {
        dao.seed(row("a1", "user-a"), row("b1", "user-b"))
        val flow = MutableStateFlow<SessionState>(SessionState.SignedIn("user-a", null))
        val (_, job) = coordinator(flow)
        runCurrent()
        assertTrue(driver.scheduled.any { it.id == "a1" })
        assertTrue(driver.cancelled.any { it.id == "b1" })

        flow.value = SessionState.SignedIn("user-b", null)
        runCurrent()
        assertTrue(driver.cancelled.any { it.id == "a1" })
        assertTrue(driver.scheduled.any { it.id == "b1" })
        assertTrue(notifier.cancelled.contains("a1".hashCode()))
        assertEquals("user-a", dao.schedules["a1"]?.ownerId)
        assertEquals("user-b", dao.schedules["b1"]?.ownerId)
        job.cancel()
    }

    @Test
    fun `sign-out disarms the account and arms the local bucket`() = runTest {
        dao.seed(row("a1", "user-a"), row("local1", "local"))
        val flow = MutableStateFlow<SessionState>(SessionState.SignedIn("user-a", null))
        val (_, job) = coordinator(flow)
        runCurrent()
        assertTrue(driver.cancelled.any { it.id == "local1" })

        flow.value = SessionState.SignedOut
        runCurrent()
        assertTrue(driver.cancelled.any { it.id == "a1" })
        assertTrue(driver.scheduled.any { it.id == "local1" })
        // Sign-out must not delete or re-own schedules.
        assertEquals(2, dao.schedules.size)
        assertEquals("user-a", dao.schedules["a1"]?.ownerId)
        job.cancel()
    }

    @Test
    fun `returning to account A re-arms it`() = runTest {
        dao.seed(row("a1", "user-a"))
        val flow = MutableStateFlow<SessionState>(SessionState.SignedIn("user-a", null))
        val (_, job) = coordinator(flow)
        runCurrent()
        flow.value = SessionState.SignedIn("user-b", null)
        runCurrent()
        val scheduledForA = driver.scheduled.count { it.id == "a1" }

        flow.value = SessionState.SignedIn("user-a", null)
        runCurrent()
        assertEquals(scheduledForA + 1, driver.scheduled.count { it.id == "a1" })
        assertEquals("scheduled", dao.schedules["a1"]?.status)
        job.cancel()
    }

    @Test
    fun `duplicate session events do not reconcile twice`() = runTest {
        dao.seed(row("a1", "user-a"))
        val flow = MutableStateFlow<SessionState>(SessionState.SignedIn("user-a", null))
        val (_, job) = coordinator(flow)
        runCurrent()
        val scheduled = driver.scheduled.size

        flow.value = SessionState.SignedIn("user-a", null)
        runCurrent()
        assertEquals(scheduled, driver.scheduled.size)
        job.cancel()
    }

    @Test
    fun `legacy local rows stay in the local bucket`() = runTest {
        dao.seed(row("legacy", "local"))
        val flow = MutableStateFlow<SessionState>(SessionState.SignedIn("user-a", null))
        val (_, job) = coordinator(flow)
        runCurrent()
        assertTrue(driver.cancelled.any { it.id == "legacy" })
        assertEquals("local", dao.schedules["legacy"]?.ownerId)
        assertEquals("scheduled", dao.schedules["legacy"]?.status)
        job.cancel()
    }

    @Test
    fun `ownerOf maps signed-out and blank ids to the local bucket`() {
        assertEquals("local", LocalScheduleAccountCoordinator.ownerOf(SessionState.SignedOut))
        assertEquals(
            "local",
            LocalScheduleAccountCoordinator.ownerOf(SessionState.SignedIn("", null)),
        )
        assertEquals(
            "user-a",
            LocalScheduleAccountCoordinator.ownerOf(SessionState.SignedIn("user-a", "a@b.c")),
        )
    }

    @Test
    fun `process restart with a different account disarms the previous owner`() = runTest {
        dao.seed(row("a1", "user-a"))
        // The previous process had armed it before dying.
        driver.scheduled.add(dao.schedules["a1"]!!)
        val flow = MutableStateFlow<SessionState>(SessionState.SignedIn("user-b", null))
        val (_, job) = coordinator(flow)
        runCurrent()
        assertTrue(driver.cancelled.any { it.id == "a1" })
        assertEquals("scheduled", dao.schedules["a1"]?.status)
        job.cancel()
    }

    @Test
    fun `already posted notification of the previous account is cancelled`() = runTest {
        dao.seed(row("a1", "user-a").copy(status = "delivered", lastOutcome = "posted"))
        val flow = MutableStateFlow<SessionState>(SessionState.SignedIn("user-a", null))
        val (_, job) = coordinator(flow)
        runCurrent()
        assertTrue(notifier.cancelled.none { it == "a1".hashCode() })

        flow.value = SessionState.SignedIn("user-b", null)
        runCurrent()
        assertTrue(notifier.cancelled.contains("a1".hashCode()))
        assertEquals("user-a", dao.schedules["a1"]?.ownerId)
        job.cancel()
    }
}
