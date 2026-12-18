package com.blitz.app.local

import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.ConversationEntity
import com.blitz.app.data.local.HandledCommandEntity
import com.blitz.app.data.local.LocalScheduleEntity
import com.blitz.app.data.local.MessageEntity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

class LocalScheduleRepositoryTest {
    private val zone = ZoneId.of("UTC")
    private var now = ZonedDateTime.of(LocalDate.of(2026, 12, 18), LocalTime.of(10, 0), zone)
    private val clock = object : LocalClock {
        override fun now() = now
        override fun zoneId() = zone
    }
    private val dao = FakeDao()
    private val driver = FakeDriver()
    private var owner = "user-a"
    private var exactAllowed = true
    private var notificationsAllowed = true
    private val permissions = object : LocalPermissionChecker {
        override fun canScheduleExactAlarms() = exactAllowed
        override fun canPostNotifications() = notificationsAllowed
    }
    private fun repository() =
        LocalScheduleRepository(dao, driver, permissions, clock, ownerId = { owner })

    private val tomorrow = LocalDate.of(2026, 12, 19).toEpochDay()

    @Test
    fun `create alarm persists then schedules exactly once`() = kotlinx.coroutines.runBlocking {
        val result = repository().createAlarm(6, 30, tomorrow, "Wake", zone)
        assertTrue(result is LocalActionResult.Scheduled)
        assertEquals(1, dao.schedules.size)
        assertEquals(1, driver.scheduled.size)
        assertTrue(driver.scheduled.first().exactRequested)
        assertTrue(dao.schedules.values.first().exactScheduled)
        assertEquals("user-a", dao.schedules.values.first().ownerId)
    }

    @Test
    fun `duplicate alarm does not reschedule`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createAlarm(6, 30, tomorrow, "Wake", zone)
        val second = repo.createAlarm(6, 30, tomorrow, "Wake", zone) as LocalActionResult.Scheduled
        assertTrue(second.exact)
        assertEquals(1, dao.schedules.size)
        assertEquals(1, driver.scheduled.size)
    }

    @Test
    fun `exact alarm denial uses inexact scheduling`() = kotlinx.coroutines.runBlocking {
        exactAllowed = false
        val result = repository().createAlarm(7, 0, tomorrow, "Wake", zone) as LocalActionResult.Scheduled
        assertTrue(!result.exact)
        assertTrue(result.description.contains("approximate"))
        assertTrue(!dao.schedules.values.first().exactScheduled)
    }

    @Test
    fun `notification denial is reported truthfully`() = kotlinx.coroutines.runBlocking {
        notificationsAllowed = false
        val result = repository().createAlarm(7, 0, tomorrow, "Wake", zone) as LocalActionResult.Scheduled
        assertTrue(result.description.contains("notifications are disabled"))
    }

    @Test
    fun `driver rejection marks schedule failed and reports failure`() = kotlinx.coroutines.runBlocking {
        driver.accept = false
        val result = repository().createAlarm(7, 0, tomorrow, "Wake", zone)
        assertTrue(result is LocalActionResult.Failed)
        assertEquals("failed", dao.schedules.values.first().status)
    }

    @Test
    fun `timer uses absolute time and survives process death`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createTimer(900_000L, "Focus") as LocalActionResult.Scheduled
        val saved = dao.schedules.values.first()
        assertEquals(saved.targetEpochMillis, now.toInstant().toEpochMilli() + 900_000L)
        assertTrue(saved.exactScheduled)

        // Simulate process death: new repository, same Room store.
        now = now.plusMinutes(5)
        val restored = repository()
        val status = restored.timerStatus() as LocalActionResult.Status
        assertTrue(status.description, status.description.contains("m "))

        restored.reconcile()
        assertEquals(2, driver.scheduled.size) // original + re-arm
    }

    @Test
    fun `timer status reports the nearest timer and does not suppress firing`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            repo.createTimer(900_000L, "Long")
            repo.createTimer(300_000L, "Short")
            val status = repo.timerStatus() as LocalActionResult.Status
            assertTrue(status.description, status.description.contains("Short"))
            // Expired timer must remain scheduled so the receiver still notifies.
            now = now.plusMinutes(10)
            val expired = repo.timerStatus() as LocalActionResult.Status
            assertTrue(expired.description.contains("finished"))
            assertTrue(dao.schedules.values.all { it.status == "scheduled" })
        }

    @Test
    fun `cancel ambiguity asks for clarification`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createAlarm(7, 0, tomorrow, "Morning", zone)
        repo.createAlarm(8, 0, tomorrow, "Morning", zone)
        val ambiguous = repo.cancel("ALARM", "Morning")
        assertTrue(ambiguous is LocalActionResult.NeedsClarification)
        assertEquals(2, dao.schedules.values.count { it.status == "scheduled" })

        val cancelled = repo.cancel("ALARM", null)
        assertTrue(cancelled is LocalActionResult.NeedsClarification)
    }

    @Test
    fun `reconcile fires expired schedules`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createAlarm(7, 0, tomorrow, "Old", zone)
        now = now.plusDays(2)
        repo.reconcile()
        assertEquals("fired", dao.schedules.values.first().status)
    }

    @Test
    fun `reconcile reports rejection and keeps schedule active for retry`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            repo.createAlarm(7, 0, tomorrow, "Wake", zone)
            driver.accept = false
            val result = repo.reconcile()
            assertTrue(result is LocalActionResult.Failed)
            assertEquals("scheduled", dao.schedules.values.first().status)
        }

    @Test
    fun `reconcile updates exactness after permission revocation`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createAlarm(7, 0, tomorrow, "Wake", zone)
        assertTrue(dao.schedules.values.first().exactScheduled)
        exactAllowed = false
        driver.exact = false
        repo.reconcile()
        assertTrue(!dao.schedules.values.first().exactScheduled)
    }

    @Test
    fun `cancel by clock time matches persisted schedule`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createAlarm(6, 30, tomorrow, "Wake", zone)
        val result = repo.cancel("ALARM", "6:30")
        assertTrue(result is LocalActionResult.Cancelled)
        assertEquals("cancelled", dao.schedules.values.first().status)
    }

    @Test
    fun `update target cancels old pending intent`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        val created = repo.createAlarm(7, 0, tomorrow, "Wake", zone) as LocalActionResult.Scheduled
        val newTarget = now.toInstant().toEpochMilli() + 3_600_000L
        repo.updateTarget(created.id, newTarget)
        assertEquals(1, driver.cancelled.size)
        assertEquals(newTarget, dao.schedules[created.id]?.targetEpochMillis)
    }

    @Test
    fun `local schedules are isolated between signed-in accounts`() =
        kotlinx.coroutines.runBlocking {
            val repoA = repository()
            val created = repoA.createAlarm(7, 0, tomorrow, "Wake", zone) as LocalActionResult.Scheduled

            owner = "user-b"
            val repoB = repository()
            val listedB = repoB.list("ALARM") as LocalActionResult.Listed
            assertEquals("No active ALARM items.", listedB.description)
            assertTrue(repoB.activeForOwner().isEmpty())
            assertTrue(repoB.cancelById(created.id) is LocalActionResult.Failed)
            assertTrue(repoB.cancel("ALARM", null) is LocalActionResult.Failed)
            assertEquals("scheduled", dao.schedules[created.id]?.status)

            // Same time/label in a different account must not collide with user A.
            val createdB = repoB.createAlarm(7, 0, tomorrow, "Wake", zone) as LocalActionResult.Scheduled
            assertNotEquals(created.id, createdB.id)
            assertEquals(2, dao.schedules.size)
            assertEquals(1, repoB.activeForOwner().size)
        }

    @Test
    fun `timer duration must be positive`() = kotlinx.coroutines.runBlocking {
        assertTrue(repository().createTimer(0L, "Zero") is LocalActionResult.Failed)
        assertTrue(repository().createTimer(-5L, "Negative") is LocalActionResult.Failed)
        assertTrue(dao.schedules.isEmpty())
    }
}

private class FakeDriver : ScheduleDriver {
    val scheduled = mutableListOf<LocalScheduleEntity>()
    val cancelled = mutableListOf<LocalScheduleEntity>()
    var accept = true
    var exact = true
    override fun schedule(entity: LocalScheduleEntity): ScheduleOutcome =
        if (accept) {
            scheduled.add(entity)
            ScheduleOutcome(true, exact = exact)
        } else {
            ScheduleOutcome(false, reason = "Android rejected the alarm request")
        }
    override fun cancel(entity: LocalScheduleEntity) { cancelled.add(entity) }
    override fun rescheduleAll(entities: List<LocalScheduleEntity>) = entities.forEach(::schedule)
}

private class FakeDao : BlitzDao {
    val schedules = linkedMapOf<String, LocalScheduleEntity>()
    var conversation: ConversationEntity? = null
    override suspend fun messageById(id: String): MessageEntity? = null
    override suspend fun messages(conversationId: String) = emptyList<MessageEntity>()
    override suspend fun upsertMessages(messages: List<MessageEntity>) = Unit
    override suspend fun conversations() = emptyList<ConversationEntity>()
    override suspend fun conversation(id: String) = conversation?.takeIf { it.id == id }
    override suspend fun upsertConversations(items: List<ConversationEntity>) = Unit
    override suspend fun clearMessages(conversationId: String) = Unit
    override suspend fun wasHandled(id: String) = null
    override suspend fun markHandled(entity: HandledCommandEntity) = Unit
    override suspend fun unmarkHandled(id: String) = Unit
    override suspend fun activeLocalSchedules() = schedules.values.filter { it.status == "scheduled" }
    override suspend fun activeLocalSchedulesForOwner(ownerId: String) =
        schedules.values.filter { it.ownerId == ownerId && it.status == "scheduled" }
    override suspend fun localSchedule(id: String) = schedules[id]
    override suspend fun ownedLocalSchedule(id: String, ownerId: String) =
        schedules[id]?.takeIf { it.ownerId == ownerId }
    override suspend fun upsertLocalSchedule(schedule: LocalScheduleEntity) { schedules[schedule.id] = schedule }
    override suspend fun setLocalScheduleStatus(id: String, status: String, now: Long) {
        schedules[id]?.copy(status = status, updatedAtMillis = now)?.let { schedules[id] = it }
    }
    override suspend fun setOwnedLocalScheduleStatus(
        id: String,
        status: String,
        now: Long,
        ownerId: String,
    ) {
        schedules[id]?.takeIf { it.ownerId == ownerId }
            ?.copy(status = status, updatedAtMillis = now)?.let { schedules[id] = it }
    }
    override suspend fun activeByType(type: String, ownerId: String) =
        schedules.values.filter {
            it.type == type && it.status == "scheduled" && it.ownerId == ownerId
        }
}
