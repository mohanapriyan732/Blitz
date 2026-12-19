package com.blitz.app.voice

/**
 * Pure voice-session state machine. No microphone is ever opened implicitly:
 * LISTENING starts only from an explicit user event.
 *
 * Barge-in rule: starting to listen always stops speech.
 */
enum class VoicePhase { IDLE, LISTENING, THINKING, SPEAKING, ERROR }

sealed interface VoiceEvent {
    data object StartListening : VoiceEvent
    data class PartialHeard(val text: String) : VoiceEvent
    data class FinalHeard(val text: String) : VoiceEvent
    data object ResponseStarted : VoiceEvent
    data object SpeakStarted : VoiceEvent
    data object SpeakFinished : VoiceEvent
    data object Interrupt : VoiceEvent
    data object Cancel : VoiceEvent
    data class Failure(val message: String) : VoiceEvent
}

data class VoiceSessionState(
    val phase: VoicePhase = VoicePhase.IDLE,
    val partial: String = "",
    val error: String? = null,
)

class VoiceSessionMachine {
    var state: VoiceSessionState = VoiceSessionState()
        private set

    /** True when handling the event must stop speech playback. */
    fun handle(event: VoiceEvent): Boolean {
        var stopSpeech = false
        when (event) {
            VoiceEvent.StartListening -> {
                stopSpeech = state.phase == VoicePhase.SPEAKING
                state = VoiceSessionState(VoicePhase.LISTENING)
            }
            is VoiceEvent.PartialHeard -> if (state.phase == VoicePhase.LISTENING) {
                state = state.copy(partial = event.text)
            }
            is VoiceEvent.FinalHeard -> if (state.phase == VoicePhase.LISTENING) {
                state = VoiceSessionState(VoicePhase.THINKING, event.text)
            }
            VoiceEvent.ResponseStarted -> if (state.phase == VoicePhase.IDLE) {
                state = VoiceSessionState(VoicePhase.THINKING)
            }
            VoiceEvent.SpeakStarted -> if (state.phase != VoicePhase.LISTENING) {
                state = VoiceSessionState(VoicePhase.SPEAKING)
            }
            VoiceEvent.SpeakFinished -> if (state.phase == VoicePhase.SPEAKING) {
                state = VoiceSessionState(VoicePhase.IDLE)
            }
            VoiceEvent.Interrupt, VoiceEvent.Cancel -> {
                stopSpeech = state.phase == VoicePhase.SPEAKING
                state = VoiceSessionState(VoicePhase.IDLE)
            }
            is VoiceEvent.Failure -> {
                state = VoiceSessionState(VoicePhase.ERROR, error = event.message)
            }
        }
        return stopSpeech
    }
}
