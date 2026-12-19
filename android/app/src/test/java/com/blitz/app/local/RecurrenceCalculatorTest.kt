package com.blitz.app.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

class RecurrenceCalculatorTest {
    private val calculator = RecurrenceCalculator()
    private val utc = ZoneId.of("UTC")
    private val now = ZonedDateTime.of(
        LocalDate.of(2026, 12, 18), LocalTime.of(10, 0), utc,
    ).toInstant()

    private fun next(
        spec: RecurrenceSpec,
        hour: Int = 7,
        zone: ZoneId = utc,
        after: Instant = now,
    ) = calculator.next(spec, hour, 0, zone, after)

    @Test
    fun `daily uses the next matching wall time`() {
        val result = next(RecurrenceSpec.Daily)!!
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2026, 12, 19), LocalTime.of(7, 0), utc).toInstant(),
            result,
        )
    }

    @Test
    fun `daily stays today when the time is still ahead`() {
        val result = next(RecurrenceSpec.Daily, hour = 23)!!
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2026, 12, 18), LocalTime.of(23, 0), utc).toInstant(),
            result,
        )
    }

    @Test
    fun `weekday recurrence skips the weekend`() {
        val friday = ZonedDateTime.of(
            LocalDate.of(2026, 12, 18), LocalTime.of(10, 0), utc,
        ).toInstant()
        val weekdays = RecurrenceSpec.Weekly(
            setOf(
                DayOfWeek.MONDAY, DayOfWeek.TUESDAY, DayOfWeek.WEDNESDAY,
                DayOfWeek.THURSDAY, DayOfWeek.FRIDAY,
            )
        )
        val result = calculator.next(weekdays, 9, 0, utc, friday)!!
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2026, 12, 21), LocalTime.of(9, 0), utc).toInstant(),
            result,
        )
    }

    @Test
    fun `selected weekdays choose the earliest matching day`() {
        val spec = RecurrenceSpec.Weekly(setOf(DayOfWeek.MONDAY, DayOfWeek.FRIDAY))
        val result = next(spec)!!
        // 18 Dec 2026 is a Friday; 07:00 already passed, so Monday 21 Dec.
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2026, 12, 21), LocalTime.of(7, 0), utc).toInstant(),
            result,
        )
    }

    @Test
    fun `monthly valid date`() {
        val result = next(RecurrenceSpec.Monthly(25))!!
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2026, 12, 25), LocalTime.of(7, 0), utc).toInstant(),
            result,
        )
    }

    @Test
    fun `monthly invalid date skips months without that day`() {
        val jan31 = ZonedDateTime.of(
            LocalDate.of(2026, 1, 31), LocalTime.of(10, 0), utc,
        ).toInstant()
        val result = calculator.next(RecurrenceSpec.Monthly(31), 9, 0, utc, jan31)!!
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2026, 3, 31), LocalTime.of(9, 0), utc).toInstant(),
            result,
        )
    }

    @Test
    fun `monthly 29 February only exists in leap years`() {
        val beforeLeapDay = ZonedDateTime.of(
            LocalDate.of(2028, 2, 28), LocalTime.of(10, 0), utc,
        ).toInstant()
        val leap = calculator.next(RecurrenceSpec.Monthly(29), 9, 0, utc, beforeLeapDay)!!
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2028, 2, 29), LocalTime.of(9, 0), utc).toInstant(),
            leap,
        )
        // Non-leap February has no 29th: the contract skips to the next month with a 29th.
        val nonLeap = calculator.next(
            RecurrenceSpec.Monthly(29), 9, 0, utc,
            ZonedDateTime.of(LocalDate.of(2027, 2, 28), LocalTime.of(10, 0), utc).toInstant(),
        )!!
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2027, 3, 29), LocalTime.of(9, 0), utc).toInstant(),
            nonLeap,
        )
    }

    @Test
    fun `dst gap resolves forward`() {
        val zone = ZoneId.of("America/New_York")
        val beforeGap = ZonedDateTime.of(
            LocalDate.of(2026, 3, 7), LocalTime.of(12, 0), zone,
        ).toInstant()
        val result = calculator.next(RecurrenceSpec.Daily, 2, 30, zone, beforeGap)!!
        val local = result.atZone(zone)
        assertEquals(LocalDate.of(2026, 3, 8), local.toLocalDate())
        assertEquals(3, local.hour) // 02:30 does not exist on that date
        assertEquals(30, local.minute)
    }

    @Test
    fun `dst overlap uses the earlier offset`() {
        val zone = ZoneId.of("America/New_York")
        val beforeOverlap = ZonedDateTime.of(
            LocalDate.of(2026, 10, 31), LocalTime.of(12, 0), zone,
        ).toInstant()
        val result = calculator.next(RecurrenceSpec.Daily, 1, 30, zone, beforeOverlap)!!
        val local = result.atZone(zone)
        assertEquals(LocalDate.of(2026, 11, 1), local.toLocalDate())
        assertEquals(1, local.hour)
        assertEquals(30, local.minute)
        // Earlier offset (-04:00) is chosen for the ambiguous time.
        assertEquals("-04:00", local.offset.id)
    }

    @Test
    fun `stored timezone is used even when the device zone differs`() {
        val stored = ZoneId.of("Asia/Tokyo")
        val result = calculator.next(RecurrenceSpec.Daily, 9, 0, stored, now)!!
        assertEquals(ZonedDateTime.of(LocalDate.of(2026, 12, 19), LocalTime.of(9, 0), stored).toInstant(), result)
    }

    @Test
    fun `advance counts missed occurrences and returns the next`() {
        val due = ZonedDateTime.of(
            LocalDate.of(2026, 12, 19), LocalTime.of(6, 30), utc,
        ).toInstant()
        val at = ZonedDateTime.of(
            LocalDate.of(2026, 12, 21), LocalTime.of(10, 0), utc,
        ).toInstant()
        val result = calculator.advance(RecurrenceSpec.Daily, 6, 30, utc, due, at)
        assertEquals(3, result.missedCount)
        assertEquals(
            ZonedDateTime.of(LocalDate.of(2026, 12, 22), LocalTime.of(6, 30), utc).toInstant(),
            result.next,
        )
    }

    @Test
    fun `advance with cap jumps to the future`() {
        val due = ZonedDateTime.of(
            LocalDate.of(2026, 1, 1), LocalTime.of(6, 30), utc,
        ).toInstant()
        val at = ZonedDateTime.of(
            LocalDate.of(2027, 1, 1), LocalTime.of(10, 0), utc,
        ).toInstant()
        val result = calculator.advance(RecurrenceSpec.Daily, 6, 30, utc, due, at, cap = 5)
        assertEquals(5, result.missedCount)
        assertTrue(result.next!!.isAfter(at))
    }

    @Test
    fun `describer renders the contract`() {
        val entity = com.blitz.app.data.local.LocalScheduleEntity(
            id = "x",
            type = "ALARM",
            label = "Wake",
            targetEpochMillis = 0,
            timezoneId = utc.id,
            recurrenceKind = "WEEKLY",
            recurrenceWeekdays = "1,5",
            recurrenceHour = 19,
            recurrenceMinute = 0,
        )
        assertEquals("Every Mon, Fri at 19:00", describeRecurrence(entity))
        assertNotNull(entity.recurrenceSpec())
        val daily = entity.copy(recurrenceKind = "NONE")
        assertNull(describeRecurrence(daily))
        assertNull(daily.recurrenceSpec())
    }
}
