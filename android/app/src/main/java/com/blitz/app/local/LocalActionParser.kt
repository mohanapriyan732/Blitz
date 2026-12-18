package com.blitz.app.local

import java.time.Duration
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.Locale

/** Injectable clock so parsing and reconciliation are deterministic in tests. */
interface LocalClock {
    fun now(): ZonedDateTime
    fun zoneId(): ZoneId
}

class SystemLocalClock : LocalClock {
    override fun now(): ZonedDateTime = ZonedDateTime.now()
    override fun zoneId(): ZoneId = ZoneId.systemDefault()
}

/**
 * Deterministic interpreter for straightforward local-action requests.
 * It never executes anything and never invents a time when ambiguous.
 */
class LocalActionParser(private val clock: LocalClock) {
    fun interpret(text: String): LocalInterpretation {
        val input = text.trim().lowercase(Locale.ROOT)
        if (input.isBlank()) return LocalInterpretation.NotLocal

        when {
            input.contains("time is left") && input.contains("timer") ||
                input.contains("timer status") ||
                input.contains("how long") && input.contains("timer") ->
                return LocalInterpretation.Proposal(LocalActionProposal.TimerStatus)

            input.contains("reminder") && (input.startsWith("what ") || input.startsWith("list ") ||
                input.contains("do i have")) ->
                return LocalInterpretation.Proposal(LocalActionProposal.ListReminders)

            input.contains("alarm") && (input.startsWith("what ") || input.startsWith("list ") ||
                input.contains("do i have")) ->
                return LocalInterpretation.Proposal(LocalActionProposal.ListAlarms)

            input.contains("cancel") -> return interpretCancel(input)

            input.contains("timer") && input.contains("for") -> return interpretTimer(input)

            input.contains("alarm") && input.contains("for") -> return interpretAlarm(input)

            input.contains("remind me") -> return interpretReminder(input)
        }
        return LocalInterpretation.NotLocal
    }

    private fun interpretCancel(input: String): LocalInterpretation {
        val type = when {
            input.contains("timer") -> "timer"
            input.contains("alarm") -> "alarm"
            input.contains("remind") -> "reminder"
            else -> return LocalInterpretation.NotLocal
        }
        val query = TIME_PATTERN.find(input)?.value?.trim()
        val action = when (type) {
            "timer" -> LocalActionProposal.CancelTimer(query)
            "alarm" -> LocalActionProposal.CancelAlarm(query)
            else -> LocalActionProposal.CancelReminder(query)
        }
        return LocalInterpretation.Proposal(action)
    }

    private fun interpretTimer(input: String): LocalInterpretation {
        val match = DURATION_PATTERN.find(input)
            ?: return LocalInterpretation.Clarification("How long should the timer run?")
        val amount = match.groupValues[1].toLongOrNull()
            ?: return LocalInterpretation.Clarification("I couldn't read the timer duration.")
        val unit = match.groupValues[2]
        val multiplier = when {
            unit.startsWith("hour") -> 3_600_000L
            unit.startsWith("min") -> 60_000L
            unit.startsWith("sec") -> 1_000L
            else -> return LocalInterpretation.Clarification("Unsupported timer unit.")
        }
        val maxAmount = MAX_DURATION_MILLIS / multiplier
        if (amount <= 0 || amount > maxAmount) {
            return LocalInterpretation.Clarification("That timer duration is out of range.")
        }
        val millis = amount * multiplier
        return LocalInterpretation.Proposal(
            LocalActionProposal.SetTimer(millis, "Timer")
        )
    }

    private fun interpretAlarm(input: String): LocalInterpretation =
        resolveClockTime(input, defaultLabel = "Alarm")?.let { (time, day, label) ->
            LocalInterpretation.Proposal(
                LocalActionProposal.SetAlarm(time.hour, time.minute, day, label, clock.zoneId())
            )
        } ?: LocalInterpretation.Clarification(
            "What time should the alarm be set for? Please include AM or PM."
        )

    private fun interpretReminder(input: String): LocalInterpretation {
        if (!TIME_PATTERN.containsMatchIn(input)) {
            return LocalInterpretation.Clarification("What time should I remind you?")
        }
        val (time, day, _) = resolveClockTime(input, defaultLabel = "Reminder")
            ?: return LocalInterpretation.Clarification(
                "Please include AM or PM for the reminder time."
            )
        val label = REMINDER_LABEL_PATTERN.find(input)?.groupValues?.get(1)?.trim()
            ?.takeIf { it.isNotBlank() } ?: "Reminder"
        return LocalInterpretation.Proposal(
            LocalActionProposal.CreateReminder(time.hour, time.minute, day, label, clock.zoneId())
        )
    }

    /** Resolves a local time against the injected clock; no invented defaults. */
    private fun resolveClockTime(
        input: String,
        defaultLabel: String,
    ): Triple<LocalTime, Long, String>? {
        val match = TIME_PATTERN.find(input) ?: return null
        var hour = match.groupValues[1].toIntOrNull() ?: return null
        val minute = match.groupValues.getOrNull(2)?.toIntOrNull() ?: 0
        if (hour !in 0..23 || minute !in 0..59) return null

        val meridiem = match.groupValues.getOrNull(3)?.lowercase().orEmpty()
        val hasMeridiem = meridiem.isNotBlank() ||
            Regex("\\b(am|pm)\\b").containsMatchIn(input)
        val morningKeyword = input.contains("morning")
        val eveningKeyword = input.contains("evening") || input.contains("night")
        val hasAmPmHint = hasMeridiem || morningKeyword || eveningKeyword

        // A bare "7" is ambiguous; a bare "19" is not.
        if (!hasAmPmHint && hour in 1..12) return null

        if (meridiem == "pm" || eveningKeyword) {
            if (hour < 12) hour += 12
        } else if (meridiem == "am" || morningKeyword) {
            if (hour == 12) hour = 0
        }

        val now = clock.now()
        var date = now.toLocalDate()
        if (input.contains("tomorrow")) date = date.plusDays(1)
        val localTime = LocalTime.of(hour, minute)
        var candidate = ZonedDateTime.of(date, localTime, clock.zoneId())
        if (!input.contains("tomorrow") && !candidate.toInstant().isAfter(now.toInstant())) {
            candidate = candidate.plusDays(1)
        }
        // ZonedDateTime.of resolves DST gaps/overlaps per java.time rules.
        val label = when {
            input.contains("study") -> "Study"
            input.contains("workout") || input.contains("gym") -> "Workout"
            else -> defaultLabel
        }
        return Triple(candidate.toLocalTime(), candidate.toLocalDate().toEpochDay(), label)
    }

    companion object {
        private const val MAX_DURATION_MILLIS = 365L * 24 * 60 * 60 * 1000
        private val TIME_PATTERN = Regex(
            "\\b(\\d{1,2})(?::(\\d{2}))?\\s*(am|pm)?\\b"
        )
        private val DURATION_PATTERN = Regex(
            "\\b(?:for\\s+)?(\\d+)\\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?)\\b"
        )
        private val REMINDER_LABEL_PATTERN =
            Regex("remind me(?: to)? ([^,]+?)(?: at |$)")
    }
}
