package com.blitz.app.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceSessionMachineTest {
    private val machine = VoiceSessionMachine()

    @Test
    fun `starts idle and never listens without an explicit event`() {
        assertEquals(VoicePhase.IDLE, machine.state.phase)
        machine.handle(VoiceEvent.PartialHeard("background noise"))
        assertEquals(VoicePhase.IDLE, machine.state.phase)
        machine.handle(VoiceEvent.SpeakStarted)
        assertEquals(VoicePhase.SPEAKING, machine.state.phase)
    }

    @Test
    fun `listening to thinking to speaking to idle`() {
        machine.handle(VoiceEvent.StartListening)
        assertEquals(VoicePhase.LISTENING, machine.state.phase)
        machine.handle(VoiceEvent.PartialHeard("hel"))
        assertEquals("hel", machine.state.partial)
        machine.handle(VoiceEvent.FinalHeard("hello"))
        assertEquals(VoicePhase.THINKING, machine.state.phase)
        assertEquals("hello", machine.state.partial)
        machine.handle(VoiceEvent.SpeakStarted)
        assertEquals(VoicePhase.SPEAKING, machine.state.phase)
        machine.handle(VoiceEvent.SpeakFinished)
        assertEquals(VoicePhase.IDLE, machine.state.phase)
    }

    @Test
    fun `barge-in stops speech when the user starts listening`() {
        machine.handle(VoiceEvent.SpeakStarted)
        assertTrue(machine.handle(VoiceEvent.StartListening))
        assertEquals(VoicePhase.LISTENING, machine.state.phase)
    }

    @Test
    fun `interrupt stops speech and returns to idle`() {
        machine.handle(VoiceEvent.SpeakStarted)
        assertTrue(machine.handle(VoiceEvent.Interrupt))
        assertEquals(VoicePhase.IDLE, machine.state.phase)
    }

    @Test
    fun `cancel is always safe`() {
        machine.handle(VoiceEvent.StartListening)
        assertFalse(machine.handle(VoiceEvent.Cancel))
        assertEquals(VoicePhase.IDLE, machine.state.phase)
    }

    @Test
    fun `failure is reported and listening can recover`() {
        machine.handle(VoiceEvent.Failure("microphone unavailable"))
        assertEquals(VoicePhase.ERROR, machine.state.phase)
        assertEquals("microphone unavailable", machine.state.error)
        machine.handle(VoiceEvent.StartListening)
        assertEquals(VoicePhase.LISTENING, machine.state.phase)
    }

    @Test
    fun `speak started does not interrupt active listening`() {
        machine.handle(VoiceEvent.StartListening)
        machine.handle(VoiceEvent.SpeakStarted)
        assertEquals(VoicePhase.LISTENING, machine.state.phase)
    }
}
