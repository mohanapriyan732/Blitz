package com.blitz.app.local

/** LLM output may only become this contract; it never touches Android APIs. */
class LocalActionExecutor(
    private val parser: LocalActionParser,
    private val repository: LocalScheduleRepository,
    private val permissions: LocalPermissionChecker,
) {
    suspend fun execute(rawText: String): LocalActionResult = when (
        val interpretation = parser.interpret(rawText)
    ) {
        is LocalInterpretation.NotLocal -> LocalActionResult.Failed("Not a local action")
        is LocalInterpretation.Clarification -> LocalActionResult.NeedsClarification(
            interpretation.question
        )
        is LocalInterpretation.Proposal -> when (val action = interpretation.action) {
            is LocalActionProposal.SetAlarm -> repository.createAlarm(
                action.hour, action.minute, action.dateEpochDay, action.label, action.timezone
            )
            is LocalActionProposal.SetTimer -> repository.createTimer(
                action.durationMillis, action.label
            )
            is LocalActionProposal.CreateReminder -> repository.createReminder(
                action.hour, action.minute, action.dateEpochDay, action.label, action.timezone
            )
            is LocalActionProposal.SetRecurringAlarm -> repository.createRecurringAlarm(
                action.recurrence, action.hour, action.minute, action.label, action.timezone
            )
            is LocalActionProposal.CreateRecurringReminder ->
                repository.createRecurringReminder(
                    action.recurrence, action.hour, action.minute, action.label, action.timezone
                )
            is LocalActionProposal.CancelAlarm -> repository.cancel("ALARM", action.query)
            is LocalActionProposal.CancelTimer -> repository.cancel("TIMER", action.query)
            is LocalActionProposal.CancelReminder -> repository.cancel("REMINDER", action.query)
            LocalActionProposal.ListAlarms -> repository.list("ALARM")
            LocalActionProposal.ListReminders -> repository.list("REMINDER")
            LocalActionProposal.TimerStatus -> repository.timerStatus()
        }

        else -> LocalActionResult.Failed("Unsupported local action")
    }
}
