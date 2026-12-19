package com.blitz.app.local

import com.blitz.app.data.local.LocalScheduleEntity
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
    private val clock = MutableLocalClock(
        ZonedDateTime.of(LocalDate.of(2026, 12, 18), LocalTime.of(10, 0), zone)
    )
    private val dao = FakeScheduleDao()
    private val driver = FakeScheduleDriver()
    private val notifier = FakeNotifier()
    private var owner = "user-a"
    private var exactAllowed = true
    private var notificationsAllowed = true
    private val permissions = object : LocalPermissionChecker {
        override fun canScheduleExactAlarms() = exactAllowed
        override fun canPostNotifications() = notificationsAllowed
    }

    private fun repository() = LocalScheduleRepository(
        dao, driver, permissions, clock, ownerId = { owner }, notifier = notifier,
    )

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
        driver.exact = false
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
    fun `driver rejection marks schedule failed and reports failure`() =
        kotlinx.coroutines.runBlocking {
            driver.accept = false
            val result = repository().createAlarm(7, 0, tomorrow, "Wake", zone)
            assertTrue(result is LocalActionResult.Failed)
            assertEquals("failed", dao.schedules.values.first().status)
        }

    @Test
    fun `timer uses absolute time and survives process death`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            repo.createTimer(900_000L, "Focus")
            val saved = dao.schedules.values.first()
            assertEquals(saved.targetEpochMillis, clock.current.toInstant().toEpochMilli() + 900_000L)
            assertTrue(saved.exactScheduled)

            // Simulate process death: new repository, same Room store.
            clock.current = clock.current.plusMinutes(5)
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
            clock.current = clock.current.plusMinutes(10)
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
    fun `reconcile marks expired one-time schedules missed`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createAlarm(7, 0, tomorrow, "Old", zone)
        clock.current = clock.current.plusDays(2)
        repo.reconcile()
        assertEquals("missed", dao.schedules.values.first().status)
        assertEquals(1, notifier.shown.count { it.first == "BLITZ schedules missed" })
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
    fun `reconcile updates exactness after permission revocation`() =
        kotlinx.coroutines.runBlocking {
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
        val newTarget = clock.current.toInstant().toEpochMilli() + 3_600_000L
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

    @Test
    fun `recurring alarm stores structured recurrence and arms one occurrence`() =
        kotlinx.coroutines.runBlocking {
            val result = repository().createRecurringAlarm(
                RecurrenceSpec.Daily, 6, 30, "Wake", zone,
            )
            assertTrue(result is LocalActionResult.Scheduled)
            val entity = dao.schedules.values.single()
            assertEquals("DAILY", entity.recurrenceKind)
            assertEquals(6, entity.recurrenceHour)
            assertEquals(30, entity.recurrenceMinute)
            assertEquals(1, driver.scheduled.size)
            // 06:30 has passed at 10:00, so the first occurrence is tomorrow.
            assertTrue(entity.targetEpochMillis > clock.current.toInstant().toEpochMilli())
        }

    @Test
    fun `weekly recurrence stores weekdays`() = kotlinx.coroutines.runBlocking {
        repository().createRecurringReminder(
            RecurrenceSpec.Weekly(
                setOf(java.time.DayOfWeek.MONDAY, java.time.DayOfWeek.FRIDAY)
            ),
            17, 0, "Study", zone,
        )
        val entity = dao.schedules.values.single()
        assertEquals("WEEKLY", entity.recurrenceKind)
        assertEquals("1,5", entity.recurrenceWeekdays)
    }

    @Test
    fun `pause cancels and resume re-arms a future occurrence`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            val created = repo.createAlarm(7, 0, tomorrow, "Wake", zone) as LocalActionResult.Scheduled
            repo.pause(created.id)
            assertEquals("paused", dao.schedules[created.id]?.status)
            assertEquals(1, driver.cancelled.size)

            repo.resume(created.id)
            assertEquals("scheduled", dao.schedules[created.id]?.status)
            assertEquals(2, driver.scheduled.size)
        }

    @Test
    fun `resume of a past one-time schedule marks it missed`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            val created = repo.createAlarm(7, 0, tomorrow, "Wake", zone) as LocalActionResult.Scheduled
            repo.pause(created.id)
            clock.current = clock.current.plusDays(2)
            val result = repo.resume(created.id) as LocalActionResult.Status
            assertTrue(result.description.contains("missed"))
            assertEquals("missed", dao.schedules[created.id]?.status)
        }

    @Test
    fun `resume of a past recurring schedule advances`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        val created = repo.createRecurringAlarm(RecurrenceSpec.Daily, 6, 30, "Wake", zone)
            as LocalActionResult.Scheduled
        repo.pause(created.id)
        clock.current = clock.current.plusDays(3)
        repo.resume(created.id)
        val entity = dao.schedules[created.id]!!
        assertEquals("scheduled", entity.status)
        assertTrue(entity.targetEpochMillis > clock.current.toInstant().toEpochMilli())
    }

    @Test
    fun `late one-time reminder within grace is delivered`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createReminder(11, 0, tomorrow, "Medication", zone)
        clock.current = clock.current.plusDays(1).withHour(11).withMinute(10)
        repo.reconcile()
        assertEquals("delivered", dao.schedules.values.first().status)
        assertTrue(notifier.shown.any { it.first == "Medication" })
    }

    @Test
    fun `late one-time reminder beyond grace is missed`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createReminder(11, 0, tomorrow, "Medication", zone)
        clock.current = clock.current.plusDays(1).withHour(12).withMinute(0)
        repo.reconcile()
        assertEquals("missed", dao.schedules.values.first().status)
        assertTrue(notifier.shown.none { it.first == "Medication" })
    }

    @Test
    fun `missed recurring advances once and counts occurrences`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            repo.createRecurringAlarm(RecurrenceSpec.Daily, 6, 30, "Wake", zone)
            clock.current = clock.current.plusDays(3)
            repo.reconcile()
            val entity = dao.schedules.values.first()
            assertEquals("scheduled", entity.status)
            assertEquals(3, entity.missedCount)
            assertEquals("missed", entity.lastOutcome)
            assertTrue(entity.targetEpochMillis > clock.current.toInstant().toEpochMilli())
            assertEquals(1, notifier.shown.count { it.first == "BLITZ schedules missed" })
        }

    @Test
    fun `reconcile disarms other owners without changing their data`() =
        kotlinx.coroutines.runBlocking {
            val foreign = LocalScheduleEntity(
                id = "foreign",
                type = "ALARM",
                label = "Private",
                targetEpochMillis = clock.current.toInstant().toEpochMilli() + 60_000,
                timezoneId = zone.id,
                ownerId = "user-b",
            )
            dao.seed(foreign)
            owner = "user-a"
            repository().reconcile()
            assertTrue(driver.cancelled.any { it.id == "foreign" })
            assertTrue(notifier.cancelled.contains("foreign".hashCode()))
            assertEquals("scheduled", dao.schedules["foreign"]?.status)
            assertEquals("user-b", dao.schedules["foreign"]?.ownerId)
            assertTrue(driver.scheduled.none { it.id == "foreign" })
        }

    @Test
    fun `legacy local bucket is not exposed to a signed-in account`() =
        kotlinx.coroutines.runBlocking {
            val legacy = LocalScheduleEntity(
                id = "legacy",
                type = "REMINDER",
                label = "Old reminder",
                targetEpochMillis = clock.current.toInstant().toEpochMilli() + 60_000,
                timezoneId = zone.id,
                ownerId = "local",
            )
            dao.seed(legacy)
            owner = "user-a"
            val repo = repository()
            assertTrue(repo.visibleForOwner().isEmpty())
            repo.reconcile()
            assertTrue(driver.cancelled.any { it.id == "legacy" })
            assertEquals("scheduled", dao.schedules["legacy"]?.status)
            assertEquals("local", dao.schedules["legacy"]?.ownerId)
        }

    @Test
    fun `reconcile is idempotent`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createAlarm(7, 0, tomorrow, "Wake", zone)
        val target = dao.schedules.values.single().targetEpochMillis
        repo.reconcile()
        repo.reconcile()
        assertEquals(1, dao.schedules.size)
        assertEquals(target, dao.schedules.values.single().targetEpochMillis)
        assertEquals("scheduled", dao.schedules.values.single().status)
    }

    @Test
    fun `failed recurring re-arm is recoverable with retry`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        val created = repo.createRecurringAlarm(RecurrenceSpec.Daily, 6, 30, "Wake", zone)
            as LocalActionResult.Scheduled
        val handler = OccurrenceHandler(dao, driver, notifier, permissions, clock, { owner })
        driver.accept = false
        val failed = handler.onAlarmFired(created.id, dao.schedules[created.id]!!.targetEpochMillis)
        assertTrue(failed is OccurrenceOutcome.Failed)
        assertEquals("failed", dao.schedules[created.id]?.status)

        driver.accept = true
        val retried = repo.retry(created.id)
        assertTrue(retried is LocalActionResult.Scheduled)
        assertEquals("scheduled", dao.schedules[created.id]?.status)
    }

    @Test
    fun `retry of a past one-time schedule marks it missed`() = kotlinx.coroutines.runBlocking {
        dao.seed(
            LocalScheduleEntity(
                id = "old",
                type = "ALARM",
                label = "Old",
                targetEpochMillis = clock.current.minusHours(1).toInstant().toEpochMilli(),
                timezoneId = zone.id,
                status = "failed",
                ownerId = "user-a",
            )
        )
        val result = repository().retry("old") as LocalActionResult.Status
        assertTrue(result.description.contains("missed"))
        assertEquals("missed", dao.schedules["old"]?.status)
    }

    @Test
    fun `repeated reconcile does not double count missed occurrences`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            repo.createRecurringAlarm(RecurrenceSpec.Daily, 6, 30, "Wake", zone)
            clock.current = clock.current.plusDays(3)
            repo.reconcile()
            val first = dao.schedules.values.single().missedCount
            assertEquals(3, first)
            repo.reconcile()
            assertEquals(first, dao.schedules.values.single().missedCount)
        }

    @Test
    fun `reminder grace boundary is inclusive at thirty minutes`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            repo.createReminder(11, 0, tomorrow, "Medication", zone)
            clock.current = clock.current.plusDays(1).withHour(11).withMinute(30)
            repo.reconcile()
            assertEquals("delivered", dao.schedules.values.single().status)
        }

    @Test
    fun `reminder one second past grace is missed`() = kotlinx.coroutines.runBlocking {
        val repo = repository()
        repo.createReminder(11, 0, tomorrow, "Medication", zone)
        clock.current = clock.current.plusDays(1).withHour(11).withMinute(30).plusSeconds(1)
        repo.reconcile()
        assertEquals("missed", dao.schedules.values.single().status)
    }

    @Test
    fun `blocked reminder is distinguishable from a missed occurrence`() =
        kotlinx.coroutines.runBlocking {
            notifier.accept = false
            val repo = repository()
            repo.createReminder(11, 0, tomorrow, "Medication", zone)
            clock.current = clock.current.plusDays(1).withHour(11).withMinute(10)
            repo.reconcile()
            val reminder = dao.schedules.values.single()
            assertEquals("missed", reminder.status)
            assertEquals("blocked", reminder.lastOutcome)

            dao.seed(
                LocalScheduleEntity(
                    id = "old-alarm",
                    type = "ALARM",
                    label = "Old",
                    targetEpochMillis = clock.current.minusHours(2).toInstant().toEpochMilli(),
                    timezoneId = zone.id,
                    ownerId = "user-a",
                )
            )
            repo.reconcile()
            val alarm = dao.schedules["old-alarm"]!!
            assertEquals("missed", alarm.status)
            assertEquals("missed", alarm.lastOutcome)
        }

    @Test
    fun `many missed recurring occurrences produce one aggregate notification`() =
        kotlinx.coroutines.runBlocking {
            val repo = repository()
            repo.createRecurringAlarm(RecurrenceSpec.Daily, 6, 30, "A", zone)
            repo.createRecurringAlarm(RecurrenceSpec.Daily, 7, 30, "B", zone)
            repo.createRecurringAlarm(RecurrenceSpec.Daily, 8, 30, "C", zone)
            clock.current = clock.current.plusDays(2)
            repo.reconcile()
            assertEquals(1, notifier.shown.count { it.first == "BLITZ schedules missed" })

            // Nothing new missed: no second summary.
            repo.reconcile()
            assertEquals(1, notifier.shown.count { it.first == "BLITZ schedules missed" })
        }
}
