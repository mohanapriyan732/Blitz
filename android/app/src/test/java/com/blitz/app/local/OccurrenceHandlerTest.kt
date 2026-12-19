package com.blitz.app.local

import com.blitz.app.data.local.LocalScheduleEntity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

class OccurrenceHandlerTest {
    private val zone = ZoneId.of("UTC")
    private val clock = MutableLocalClock(
        ZonedDateTime.of(LocalDate.of(2026, 12, 18), LocalTime.of(10, 0), zone)
    )
    private val dao = FakeScheduleDao()
    private val driver = FakeScheduleDriver()
    private val notifier = FakeNotifier()
    private var owner = "user-a"
    private val permissions = object : LocalPermissionChecker {
        override fun canScheduleExactAlarms() = true
        override fun canPostNotifications() = true
    }

    private fun handler() = OccurrenceHandler(
        dao, driver, notifier, permissions, clock, ownerId = { owner },
    )

    private fun oneTime(
        id: String = "one",
        target: Long = clock.current.toInstant().toEpochMilli() + 60_000,
        status: String = "scheduled",
        ownerId: String = "user-a",
    ) = LocalScheduleEntity(
        id = id,
        type = "ALARM",
        label = "Wake",
        targetEpochMillis = target,
        timezoneId = zone.id,
        status = status,
        ownerId = ownerId,
    )

    private fun recurring(): LocalScheduleEntity {
        val target = clock.current.plusDays(1).withHour(6).withMinute(30)
        return LocalScheduleEntity(
            id = "daily",
            type = "ALARM",
            label = "Wake",
            targetEpochMillis = target.toInstant().toEpochMilli(),
            timezoneId = zone.id,
            recurrenceKind = "DAILY",
            recurrenceHour = 6,
            recurrenceMinute = 30,
            ownerId = "user-a",
        )
    }

    @Test
    fun `one-time broadcast delivers and marks delivered`() = runBlocking {
        val entity = oneTime()
        dao.seed(entity)
        val outcome = handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertTrue(outcome is OccurrenceOutcome.Handled)
        assertEquals(1, notifier.shown.size)
        assertEquals("delivered", dao.schedules[entity.id]?.status)
        assertEquals("posted", dao.schedules[entity.id]?.lastOutcome)
    }

    @Test
    fun `blocked notification is recorded as missed`() = runBlocking {
        notifier.accept = false
        val entity = oneTime()
        dao.seed(entity)
        handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertEquals("missed", dao.schedules[entity.id]?.status)
        assertEquals("blocked", dao.schedules[entity.id]?.lastOutcome)
    }

    @Test
    fun `duplicate broadcast does not notify twice`() = runBlocking {
        val entity = oneTime()
        dao.seed(entity)
        val handler = handler()
        handler.onAlarmFired(entity.id, entity.targetEpochMillis)
        val second = handler.onAlarmFired(entity.id, entity.targetEpochMillis)
        assertEquals(OccurrenceOutcome.Ignored, second)
        assertEquals(1, notifier.shown.size)
    }

    @Test
    fun `stale occurrence is ignored`() = runBlocking {
        val entity = oneTime()
        dao.seed(entity)
        val outcome = handler().onAlarmFired(entity.id, entity.targetEpochMillis - 5_000)
        assertEquals(OccurrenceOutcome.Ignored, outcome)
        assertTrue(notifier.shown.isEmpty())
        assertEquals("scheduled", dao.schedules[entity.id]?.status)
    }

    @Test
    fun `owner mismatch is ignored and disarmed`() = runBlocking {
        val entity = oneTime(ownerId = "user-a")
        dao.seed(entity)
        owner = "user-b"
        val outcome = handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertEquals(OccurrenceOutcome.Ignored, outcome)
        assertTrue(notifier.shown.isEmpty())
        assertTrue(driver.cancelled.any { it.id == entity.id })
        assertTrue(notifier.cancelled.contains(entity.id.hashCode()))
        assertEquals("scheduled", dao.schedules[entity.id]?.status)
    }

    @Test
    fun `paused schedule is ignored`() = runBlocking {
        val entity = oneTime(status = "paused")
        dao.seed(entity)
        assertEquals(OccurrenceOutcome.Ignored, handler().onAlarmFired(entity.id, entity.targetEpochMillis))
        assertTrue(notifier.shown.isEmpty())
    }

    @Test
    fun `recurring broadcast advances and re-arms`() = runBlocking {
        val entity = recurring()
        dao.seed(entity)
        val outcome = handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertTrue(outcome is OccurrenceOutcome.Handled)
        val updated = dao.schedules[entity.id]!!
        assertEquals("scheduled", updated.status)
        assertTrue(updated.targetEpochMillis > entity.targetEpochMillis)
        assertEquals(entity.targetEpochMillis, updated.lastOccurrenceEpochMillis)
        assertEquals(1, driver.scheduled.size)
        assertEquals(0, updated.missedCount)
    }

    @Test
    fun `late recurring broadcast counts skipped occurrences`() = runBlocking {
        val entity = recurring()
        dao.seed(entity)
        clock.current = clock.current.plusDays(3)
        handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        val updated = dao.schedules[entity.id]!!
        assertEquals(2, updated.missedCount)
        assertEquals("posted", updated.lastOutcome)
        assertTrue(updated.targetEpochMillis > clock.current.toInstant().toEpochMilli())
    }

    @Test
    fun `missing recurrence definition marks failed`() = runBlocking {
        val entity = recurring().copy(recurrenceHour = null)
        dao.seed(entity)
        val outcome = handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertTrue(outcome is OccurrenceOutcome.Failed)
        assertEquals("failed", dao.schedules[entity.id]?.status)
    }

    @Test
    fun `re-arm rejection marks failed`() = runBlocking {
        val entity = recurring()
        dao.seed(entity)
        driver.accept = false
        val outcome = handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertTrue(outcome is OccurrenceOutcome.Failed)
        assertEquals("failed", dao.schedules[entity.id]?.status)
    }

    @Test
    fun `concurrent duplicate broadcasts deliver once`() = runBlocking {
        val entity = oneTime()
        dao.seed(entity)
        val handler = handler()
        val results = listOf(
            async(Dispatchers.Default) {
                handler.onAlarmFired(entity.id, entity.targetEpochMillis)
            },
            async(Dispatchers.Default) {
                handler.onAlarmFired(entity.id, entity.targetEpochMillis)
            },
        ).awaitAll()
        assertEquals(1, results.count { it is OccurrenceOutcome.Handled })
        assertEquals(1, notifier.shown.size)
        assertEquals("delivered", dao.schedules[entity.id]?.status)
    }

    @Test
    fun `concurrent recurring broadcasts advance exactly once`() = runBlocking {
        val entity = recurring()
        dao.seed(entity)
        val handler = handler()
        val target = entity.targetEpochMillis
        listOf(
            async(Dispatchers.Default) { handler.onAlarmFired(entity.id, target) },
            async(Dispatchers.Default) { handler.onAlarmFired(entity.id, target) },
        ).awaitAll()
        // Daily at a fixed UTC wall time: exactly one day, not two.
        assertEquals(target + 86_400_000L, dao.schedules[entity.id]?.targetEpochMillis)
        assertEquals(1, driver.scheduled.size)
    }

    @Test
    fun `owner change during posting retracts the notification`() = runBlocking {
        val entity = oneTime(ownerId = "user-a")
        dao.seed(entity)
        owner = "user-a"
        notifier.onShow = { owner = "user-b" }
        val outcome = handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertEquals(OccurrenceOutcome.Ignored, outcome)
        assertTrue(notifier.cancelled.contains(entity.id.hashCode()))
        assertEquals("scheduled", dao.schedules[entity.id]?.status)
        assertEquals(null, dao.schedules[entity.id]?.lastOutcome)
    }

    @Test
    fun `crash after posting leaves the row scheduled and may redeliver`() = runBlocking {
        val entity = oneTime()
        dao.seed(entity)
        notifier.throwAfterShow = true
        val first = runCatching { handler().onAlarmFired(entity.id, entity.targetEpochMillis) }
        assertTrue(first.isFailure)
        // Never silently marked delivered without knowing the state.
        assertEquals("scheduled", dao.schedules[entity.id]?.status)

        notifier.throwAfterShow = false
        handler().onAlarmFired(entity.id, entity.targetEpochMillis)
        assertEquals("delivered", dao.schedules[entity.id]?.status)
        // Documented at-least-once residual: the first notification was posted
        // before the simulated crash, so a retry can duplicate it.
        assertEquals(2, notifier.shown.size)
    }
}
