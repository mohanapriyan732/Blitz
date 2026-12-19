package com.blitz.app.conversation

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.AppContainer
import com.blitz.app.data.model.Conversation
import com.blitz.app.data.model.Message
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.launch

data class AssistantUiState(
    val conversations: List<Conversation> = emptyList(),
    val activeConversationId: String? = null,
    val messages: List<Message> = emptyList(),
    val streamingText: String = "",
    val isStreaming: Boolean = false,
    val isResolvingLocal: Boolean = false,
    val isLoading: Boolean = false,
    val error: String? = null,
    val retry: RetryContext? = null,
)

data class RetryContext(val conversationId: String, val text: String, val clientMessageId: String)

class AssistantViewModel(
    private val container: AppContainer,
) : ViewModel() {
    private val _state = MutableStateFlow(AssistantUiState())
    val state: StateFlow<AssistantUiState> = _state.asStateFlow()
    private var streamJob: Job? = null

    fun loadConversations() = viewModelScope.launch {
        _state.value = _state.value.copy(isLoading = true, error = null)
        when (val result = container.conversations.list()) {
            is com.blitz.app.core.AppResult.Success -> _state.value = _state.value.copy(
                conversations = result.value,
                isLoading = false,
            )
            is com.blitz.app.core.AppResult.Failure -> _state.value = _state.value.copy(
                isLoading = false,
                error = result.message,
            )
        }
    }

    fun openConversation(id: String) = viewModelScope.launch {
        _state.value = _state.value.copy(
            activeConversationId = id,
            isLoading = true,
            error = null,
            streamingText = "",
            retry = null,
        )
        when (val result = container.conversations.loadMessages(id)) {
            is com.blitz.app.core.AppResult.Success -> _state.value = _state.value.copy(
                messages = result.value,
                isLoading = false,
            )
            is com.blitz.app.core.AppResult.Failure -> _state.value = _state.value.copy(
                isLoading = false,
                error = result.message,
            )
        }
    }

    fun newConversation() = viewModelScope.launch {
        when (val result = container.conversations.create("New conversation")) {
            is com.blitz.app.core.AppResult.Success -> {
                _state.value = _state.value.copy(
                    conversations = listOf(result.value) + _state.value.conversations,
                    activeConversationId = result.value.id,
                    messages = emptyList(),
                    streamingText = "",
                    retry = null,
                    error = null,
                )
            }
            is com.blitz.app.core.AppResult.Failure ->
                _state.value = _state.value.copy(error = result.message)
        }
    }

    fun send(text: String) {
        if (_state.value.isStreaming || _state.value.isResolvingLocal) return
        val conversationId = _state.value.activeConversationId ?: run {
            _state.value = _state.value.copy(error = "Create a conversation first")
            return
        }
        val clientId = java.util.UUID.randomUUID().toString()
        viewModelScope.launch {
            _state.value = _state.value.copy(isResolvingLocal = true)
            val result = container.localActions.execute(text)
            if (result is com.blitz.app.local.LocalActionResult.Failed &&
                result.reason == "Not a local action"
            ) {
                _state.value = _state.value.copy(isResolvingLocal = false)
                startStream(conversationId, text, clientId)
            } else {
                appendLocalExchange(conversationId, text, describe(result), clientId)
            }
        }
    }

    private fun describe(result: com.blitz.app.local.LocalActionResult): String =
        when (result) {
            is com.blitz.app.local.LocalActionResult.Scheduled -> result.description
            is com.blitz.app.local.LocalActionResult.Cancelled -> result.description
            is com.blitz.app.local.LocalActionResult.Listed -> result.description
            is com.blitz.app.local.LocalActionResult.Status -> result.description
            is com.blitz.app.local.LocalActionResult.NeedsClarification -> result.question
            is com.blitz.app.local.LocalActionResult.Failed -> result.reason
        }

    private fun appendLocalExchange(
        conversationId: String,
        text: String,
        response: String,
        clientId: String,
    ) {
        val now = java.time.Instant.now().toString()
        val user = Message("local-user-$clientId", conversationId, "user", text, clientMessageId = clientId, createdAt = now)
        val assistant = Message("local-reply-$clientId", conversationId, "assistant", response, createdAt = now)
        _state.value = _state.value.copy(
            messages = _state.value.messages + user + assistant,
            isResolvingLocal = false,
            error = null,
        )
        viewModelScope.launch {
            container.conversations.saveLocalExchange(conversationId, user, assistant)
        }
    }

    /** Stops the in-flight reply; partial streamed text is discarded. */
    fun cancelResponse() {
        streamJob?.cancel()
        streamJob = null
        _state.value = _state.value.copy(
            isStreaming = false,
            streamingText = "",
            retry = null,
        )
    }

    fun retry() {
        if (_state.value.isStreaming) return
        val context = _state.value.retry ?: return
        startStream(context.conversationId, context.text, context.clientMessageId)
    }

    fun clearError() { _state.value = _state.value.copy(error = null) }

    private fun startStream(conversationId: String, text: String, clientId: String) {
        val queued = Message(
            id = "local-$clientId",
            conversationId = conversationId,
            role = "user",
            content = text,
            clientMessageId = clientId,
            createdAt = java.time.Instant.now().toString(),
        )
        _state.value = _state.value.copy(
            messages = _state.value.messages.filterNot { it.id == "local-$clientId" } + queued,
            isStreaming = true,
            streamingText = "",
            error = null,
            retry = null,
        )
        streamJob = viewModelScope.launch {
            container.conversations.streamChat(conversationId, text, clientId)
                .catch { emit(ChatEvent.Failure(com.blitz.app.core.AppResult.Failure(it.message ?: "Stream failed"))) }
                .collect { event ->
                    when (event) {
                        is ChatEvent.UserQueued -> Unit
                        is ChatEvent.Started -> Unit
                        is ChatEvent.Delta -> _state.value = _state.value.copy(
                            streamingText = _state.value.streamingText + event.text
                        )
                        is ChatEvent.Completed -> {
                            _state.value = _state.value.copy(
                                messages = _state.value.messages.filter { it.id != "local-$clientId" } +
                                    event.assistantMessage,
                                streamingText = "",
                                isStreaming = false,
                            )
                        }
                        is ChatEvent.Failure -> _state.value = _state.value.copy(
                            isStreaming = false,
                            streamingText = "",
                            error = event.failure.message,
                            retry = RetryContext(conversationId, text, clientId),
                        )
                    }
                }
        }
    }

    override fun onCleared() {
        super.onCleared()
    }
}
