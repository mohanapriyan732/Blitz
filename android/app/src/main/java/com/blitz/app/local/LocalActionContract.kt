package com.blitz.app.local

import java.time.DayOfWeek
import java.time.ZoneId

/** Supported recurrence contract. Deliberately limited and structured. */
sealed interface RecurrenceSpec {
    data object Daily : RecurrenceSpec
    data class Weekly(val days: Set<DayOfWeek>) : RecurrenceSpec
    data class Monthly(val dayOfMonth: Int) : RecurrenceSpec
}

/** Typed proposal produced by deterministic parsing or an LLM. Never executable. */
sealed interface LocalActionProposal {
    data class SetAlarm(
        val hour: Int,
        val minute: Int,
        val dateEpochDay: Long,
        val label: String,
        val timezone: ZoneId,
    ) : LocalActionProposal

    data class SetTimer(
        val durationMillis: Long,
        val label: String,
    ) : LocalActionProposal

    data class CreateReminder(
        val hour: Int,
        val minute: Int,
        val dateEpochDay: Long,
        val label: String,
        val timezone: ZoneId,
    ) : LocalActionProposal

    data class SetRecurringAlarm(
        val recurrence: RecurrenceSpec,
        val hour: Int,
        val minute: Int,
        val label: String,
        val timezone: ZoneId,
    ) : LocalActionProposal

    data class CreateRecurringReminder(
        val recurrence: RecurrenceSpec,
        val hour: Int,
        val minute: Int,
        val label: String,
        val timezone: ZoneId,
    ) : LocalActionProposal

    data class CancelAlarm(val query: String?) : LocalActionProposal
    data class CancelTimer(val query: String?) : LocalActionProposal
    data class CancelReminder(val query: String?) : LocalActionProposal
    data object ListAlarms : LocalActionProposal
    data object ListReminders : LocalActionProposal
    data object TimerStatus : LocalActionProposal
}

sealed interface LocalInterpretation {
    data class Proposal(val action: LocalActionProposal) : LocalInterpretation
    data class Clarification(val question: String) : LocalInterpretation
    data object NotLocal : LocalInterpretation
}

/** Truthful outcome; no action is claimed successful before Android confirms it. */
sealed interface LocalActionResult {
    data class Scheduled(val id: String, val description: String, val exact: Boolean) : LocalActionResult
    data class Cancelled(val count: Int, val description: String) : LocalActionResult
    data class Listed(val description: String) : LocalActionResult
    data class Status(val description: String) : LocalActionResult
    data class NeedsClarification(val question: String) : LocalActionResult
    data class Failed(val reason: String) : LocalActionResult
}
