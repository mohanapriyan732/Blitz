package com.blitz.app.ui.state

import com.blitz.app.conversation.AssistantUiState
import com.blitz.app.conversation.RetryContext
import com.blitz.app.core.UiState
import com.blitz.app.voice.VoiceState
import com.blitz.app.workflow.ActivityUiState
import com.blitz.app.workflow.ApprovalUiState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ConversationStateTest {
    @Test
    fun `streaming state holds partial text`() {
        val state = AssistantUiState(isStreaming = true, streamingText = "Hel")
        assertTrue(state.isStreaming)
        assertEquals("Hel", state.streamingText)
    }

    @Test
    fun `retry context preserves conversation id and text`() {
        val state = AssistantUiState(
            error = "Connection interrupted",
            retry = RetryContext("c1", "hello", "client-1"),
        )
        assertEquals("c1", state.retry?.conversationId)
        assertEquals("hello", state.retry?.text)
        assertNotNull(state.error)
    }
}

class VoiceStateTest {
    @Test
    fun `voice states are distinct`() {
        assertTrue(VoiceState.Idle !is VoiceState.Listening)
        assertEquals("hi", (VoiceState.Result("hi") as VoiceState.Result).text)
        assertTrue((VoiceState.Error("no mic") as VoiceState.Error).message.isNotBlank())
    }
}

class WorkflowStateTest {
    @Test
    fun `activity and approval states expose loading and errors`() {
        assertTrue(ActivityUiState(isLoading = true).isLoading)
        assertEquals("offline", ActivityUiState(error = "offline").error)
        assertTrue(ApprovalUiState().pending.isEmpty())
    }

    @Test
    fun `generic ui state covers loading success and error`() {
        assertTrue(UiState.Loading is UiState<*>)
        assertEquals(1, (UiState.Success(1) as UiState.Success<Int>).data)
        assertEquals("x", (UiState.Error("x") as UiState.Error).message)
    }
}
