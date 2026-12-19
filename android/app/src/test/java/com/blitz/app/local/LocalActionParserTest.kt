package com.blitz.app.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

class LocalActionParserTest {
    private val utc = ZoneId.of("UTC")
    private val now = ZonedDateTime.of(LocalDate.of(2026, 12, 18), LocalTime.of(10, 0), utc)
    private val clock = object : LocalClock {
        override fun now() = now
        override fun zoneId() = utc
    }
    private val parser = LocalActionParser(clock)

    @Test
    fun `alarm tomorrow morning resolved`() {
        val result = parser.interpret("Set an alarm for 6:30 tomorrow morning")
        val action = (result as LocalInterpretation.Proposal).action as LocalActionProposal.SetAlarm
        assertEquals(6, action.hour)
        assertEquals(30, action.minute)
        assertEquals(LocalDate.of(2026, 12, 19).toEpochDay(), action.dateEpochDay)
    }

    @Test
    fun `timer duration resolved`() {
        val result = parser.interpret("Set a timer for 15 minutes")
        val action = (result as LocalInterpretation.Proposal).action as LocalActionProposal.SetTimer
        assertEquals(900_000L, action.durationMillis)
    }

    @Test
    fun `reminder with label and pm resolved`() {
        val result = parser.interpret("Remind me to study at 7 PM")
        val action = (result as LocalInterpretation.Proposal).action as LocalActionProposal.CreateReminder
        assertEquals(19, action.hour)
        assertEquals("study", action.label.lowercase())
    }

    @Test
    fun `cancel alarm extracts query`() {
        val action = (parser.interpret("Cancel my 6:30 alarm") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.CancelAlarm
        assertEquals("6:30", action.query)
    }

    @Test
    fun `list and status intents`() {
        assertTrue(parser.interpret("What reminders do I have today?") is LocalInterpretation.Proposal)
        val status = (parser.interpret("How much time is left on my timer?") as LocalInterpretation.Proposal)
            .action
        assertTrue(status is LocalActionProposal.TimerStatus)
    }

    @Test
    fun `ambiguous bare hour asks for clarification`() {
        assertTrue(parser.interpret("Set an alarm for 7") is LocalInterpretation.Clarification)
    }

    @Test
    fun `reminder without time asks for clarification`() {
        assertTrue(parser.interpret("Remind me tomorrow") is LocalInterpretation.Clarification)
    }

    @Test
    fun `non local text is not intercepted`() {
        assertTrue(parser.interpret("What is the capital of France?") is LocalInterpretation.NotLocal)
    }

    @Test
    fun `24 hour alarm keeps alarm label`() {
        val action = (parser.interpret("Set an alarm for 19:00") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.SetAlarm
        assertEquals(19, action.hour)
        assertEquals("Alarm", action.label)
    }

    @Test
    fun `daily recurring alarm parsed`() {
        val action = (parser.interpret("Wake me up every day at 6:30 AM") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.SetRecurringAlarm
        assertEquals(RecurrenceSpec.Daily, action.recurrence)
        assertEquals(6, action.hour)
        assertEquals(30, action.minute)
    }

    @Test
    fun `weekday recurring reminder parsed with label`() {
        val action = (parser.interpret("Remind me to study every weekday at 7 PM") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.CreateRecurringReminder
        assertEquals(
            RecurrenceSpec.Weekly(
                setOf(
                    java.time.DayOfWeek.MONDAY,
                    java.time.DayOfWeek.TUESDAY,
                    java.time.DayOfWeek.WEDNESDAY,
                    java.time.DayOfWeek.THURSDAY,
                    java.time.DayOfWeek.FRIDAY,
                )
            ),
            action.recurrence,
        )
        assertEquals("study", action.label)
        assertEquals(19, action.hour)
    }

    @Test
    fun `selected weekdays parsed`() {
        val action = (parser.interpret("Remind me every Monday and Friday at 5 PM") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.CreateRecurringReminder
        assertEquals(
            RecurrenceSpec.Weekly(
                setOf(java.time.DayOfWeek.MONDAY, java.time.DayOfWeek.FRIDAY)
            ),
            action.recurrence,
        )
        assertEquals("Reminder", action.label)
    }

    @Test
    fun `monthly recurrence parsed`() {
        val action = (parser.interpret("Every month on the 15th at 9 AM") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.SetRecurringAlarm
        assertEquals(RecurrenceSpec.Monthly(15), action.recurrence)
        assertEquals(9, action.hour)
    }

    @Test
    fun `monthly reminder of every month parsed`() {
        val action = (parser.interpret("Remind me on the 15th of every month at 9 am") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.CreateRecurringReminder
        assertEquals(RecurrenceSpec.Monthly(15), action.recurrence)
        assertEquals("Reminder", action.label)
    }

    @Test
    fun `multiple monthly days ask for clarification`() {
        assertTrue(
            parser.interpret("Every month on the 15th and 20th at 9 AM") is
                LocalInterpretation.Clarification
        )
    }

    @Test
    fun `recurrence without time asks for clarification`() {
        assertTrue(parser.interpret("Every Monday") is LocalInterpretation.Clarification)
    }

    @Test
    fun `recurring bare hour asks for clarification`() {
        assertTrue(parser.interpret("Every day at 7") is LocalInterpretation.Clarification)
    }

    @Test
    fun `recurring timer is rejected`() {
        assertTrue(parser.interpret("Set a timer every 5 minutes") is LocalInterpretation.Clarification)
    }

    @Test
    fun `ordinary conversation with every is not intercepted`() {
        assertTrue(parser.interpret("I run every day at 6 am") is LocalInterpretation.NotLocal)
    }

    @Test
    fun `absurd timer duration is rejected without overflow`() {
        val result = parser.interpret("Set a timer for 999999999999999999 hours")
        assertTrue(result is LocalInterpretation.Clarification)
    }

    @Test
    fun `dst gap resolves forward`() {
        val zone = ZoneId.of("America/New_York")
        val fixed = ZonedDateTime.of(LocalDate.of(2026, 3, 7), LocalTime.of(12, 0), zone)
        val dstParser = LocalActionParser(object : LocalClock {
            override fun now() = fixed
            override fun zoneId() = zone
        })
        val action = (dstParser.interpret("Set an alarm for 2:30 tomorrow am") as LocalInterpretation.Proposal)
            .action as LocalActionProposal.SetAlarm
        val resolved = ZonedDateTime.of(
            LocalDate.ofEpochDay(action.dateEpochDay),
            LocalTime.of(action.hour, action.minute),
            zone,
        )
        assertEquals(LocalDate.of(2026, 3, 8), resolved.toLocalDate())
        assertEquals(3, resolved.hour) // 02:30 does not exist; java.time shifts forward
        assertEquals(30, resolved.minute)
    }
}
