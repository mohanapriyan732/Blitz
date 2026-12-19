package com.blitz.app.ui.screens

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.agentactivity.AgentActivityEvent
import com.blitz.app.agentactivity.AgentActivityViewModel
import com.blitz.app.agentactivity.AgentEventKind
import com.blitz.app.conversation.AssistantViewModel
import com.blitz.app.data.model.Message
import com.blitz.app.ui.neon.AgentActivityTerminal
import com.blitz.app.ui.neon.BlitzWordmark
import com.blitz.app.ui.theme.NeonCyan
import com.blitz.app.ui.theme.NeonPink
import com.blitz.app.voice.SpeechChunker
import com.blitz.app.voice.SpeechController
import com.blitz.app.voice.SpeechState
import com.blitz.app.voice.VoiceController
import com.blitz.app.voice.VoiceState

@Composable
fun AssistantScreen(container: AppContainer) {
    val vm: AssistantViewModel = viewModel { AssistantViewModel(container) }
    val activityVm: AgentActivityViewModel = viewModel {
        AgentActivityViewModel(container.agentActivity)
    }
    val state by vm.state.collectAsState()
    val activityState by activityVm.state.collectAsState()
    var draft by remember { mutableStateOf("") }
    val voice = remember { VoiceController(container.androidContext()) }
    val speech = remember { SpeechController(container.androidContext()) }
    val voiceState by voice.state.collectAsState()
    val speechState by speech.state.collectAsState()
    val listState = rememberLazyListState()
    val settings = remember { com.blitz.app.settings.SettingsStore(container.androidContext()) }
    val voiceReplies by settings.voiceRepliesFlow.collectAsState(initial = false)
    val speechRate by settings.speechRateFlow.collectAsState(initial = 1.0f)
    val speechLanguage by settings.speechLanguageFlow.collectAsState(initial = "")
    var lastSpokenId by remember { mutableStateOf<String?>(null) }
    val chunker = remember { SpeechChunker() }
    var spokenUpTo by remember { mutableStateOf(0) }
    var streamedSpeech by remember { mutableStateOf(false) }

    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) voice.start(speechLanguage.ifBlank { null })
    }

    DisposableEffect(Unit) {
        onDispose {
            voice.destroy()
            speech.shutdown()
        }
    }

    LaunchedEffect(Unit) {
        vm.loadConversations()
        state.activeConversationId?.let(vm::openConversation)
        activityVm.refresh()
    }
    LaunchedEffect(state.messages.size, state.streamingText) {
        if (state.messages.isNotEmpty()) listState.animateScrollToItem(state.messages.size - 1)
    }
    LaunchedEffect(voiceState) {
        if (voiceState is VoiceState.Result) draft = (voiceState as VoiceState.Result).text
    }
    LaunchedEffect(speechLanguage, speechRate) {
        speech.configure(speechLanguage.ifBlank { null }, speechRate)
    }
    // Stream spoken replies sentence by sentence while SSE text arrives.
    LaunchedEffect(state.streamingText, state.isStreaming, voiceReplies) {
        if (!voiceReplies) return@LaunchedEffect
        if (state.streamingText.length < spokenUpTo) {
            // A new stream started: reset the chunker and the cursor.
            spokenUpTo = 0
            chunker.flush()
        }
        if (state.streamingText.length > spokenUpTo) {
            val delta = state.streamingText.substring(spokenUpTo)
            spokenUpTo = state.streamingText.length
            val chunks = chunker.append(delta)
            if (chunks.isNotEmpty()) streamedSpeech = true
            chunks.forEach(speech::enqueue)
        }
        if (!state.isStreaming) {
            val tail = chunker.flush()
            if (tail != null) {
                streamedSpeech = true
                speech.enqueue(tail)
            }
        }
    }
    LaunchedEffect(state.messages, voiceReplies) {
        val latest = state.messages.lastOrNull { it.role == "assistant" }
        if (voiceReplies && latest != null && latest.id != lastSpokenId) {
            lastSpokenId = latest.id
            // Streaming already spoke it; never repeat the whole reply.
            if (streamedSpeech) {
                streamedSpeech = false
            } else {
                speech.speak(latest.content)
            }
        }
    }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            BlitzWordmark(fontSize = 26.sp)
            Spacer(Modifier.weight(1f))
            TextButton(onClick = { vm.newConversation() }) { Text("New") }
        }
        if (state.conversations.isNotEmpty()) {
            androidx.compose.foundation.lazy.LazyRow {
                items(state.conversations.take(8)) { conversation ->
                    androidx.compose.material3.FilterChip(
                        selected = conversation.id == state.activeConversationId,
                        onClick = { vm.openConversation(conversation.id) },
                        label = { Text(conversation.title.ifBlank { "Conversation" }, maxLines = 1) },
                    )
                }
            }
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            state = listState,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(state.messages, key = { it.id }) { message -> MessageBubble(message) }
            if (state.isStreaming || state.streamingText.isNotBlank()) {
                item {
                    MessageBubble(
                        Message(
                            id = "streaming",
                            conversationId = state.activeConversationId.orEmpty(),
                            role = "assistant",
                            content = state.streamingText.ifBlank { "…" },
                            createdAt = "",
                        )
                    )
                }
            }
        }

        val liveActivity = when {
            state.error != null -> AgentActivityEvent(
                id = "live:error",
                kind = AgentEventKind.ERROR,
                title = "Assistant error",
                detail = state.error.orEmpty().take(120),
                source = "assistant",
            )
            state.isStreaming -> AgentActivityEvent(
                id = "live:active",
                kind = AgentEventKind.ACTIVE,
                title = "Assistant responding",
                detail = "streaming reply",
                source = "assistant",
            )
            state.isResolvingLocal -> AgentActivityEvent(
                id = "live:local",
                kind = AgentEventKind.ACTIVE,
                title = "Handling locally",
                detail = "on-device action",
                source = "assistant",
            )
            else -> null
        }
        AgentActivityTerminal(
            state = activityState,
            live = liveActivity,
            onRefresh = activityVm::refresh,
            onToggle = activityVm::toggleExpanded,
            modifier = Modifier.padding(vertical = 6.dp),
        )

        state.error?.let { error ->
            Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
            if (state.retry != null) TextButton(onClick = { vm.retry() }) { Text("Retry") }
        }

        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = draft,
                onValueChange = { draft = it },
                modifier = Modifier.weight(1f),
                label = { Text("Message BLITZ") },
                maxLines = 4,
                enabled = !state.isStreaming,
            )
            Button(
                onClick = {
                    if (draft.isNotBlank()) {
                        vm.send(draft.trim())
                        draft = ""
                    }
                },
                enabled = draft.isNotBlank() && state.activeConversationId != null && !state.isStreaming,
                modifier = Modifier.padding(start = 8.dp),
            ) { Text("Send") }
        }

        Row(verticalAlignment = Alignment.CenterVertically) {
            Button(
                onClick = {
                    if (voiceState is VoiceState.Listening) {
                        voice.stop()
                    } else {
                        // Barge-in: speaking stops as soon as the user talks.
                        speech.stop()
                        permissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                    }
                },
                enabled = voice.supported,
            ) {
                Text(if (voiceState is VoiceState.Listening) "Stop listening" else "Hold to speak")
            }
            TextButton(onClick = { voice.cancel() }) { Text("Cancel") }
            TextButton(onClick = {
                val text = state.messages.lastOrNull { it.role == "assistant" }?.content
                if (!text.isNullOrBlank()) speech.speak(text)
            }) { Text(if (speechState is SpeechState.Speaking) "Stop speech" else "Speak reply") }
            if (state.isStreaming) {
                TextButton(onClick = {
                    speech.stop()
                    vm.cancelResponse()
                }) { Text("Cancel response") }
            }
        }
        val voiceStatus = when {
            voiceState is VoiceState.Listening -> "Listening…"
            voiceState is VoiceState.Partial -> "Listening: ${(voiceState as VoiceState.Partial).text}"
            voiceState is VoiceState.Processing -> "Processing speech…"
            speechState is SpeechState.Speaking -> "Speaking…"
            state.isStreaming -> "Thinking…"
            else -> null
        }
        voiceStatus?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
        Text(
            if (voice.usesOnDeviceRecognition) {
                "Speech recognition prefers on-device processing"
            } else {
                "Speech recognition may use the device's speech service"
            },
            style = MaterialTheme.typography.bodySmall,
        )
        if (voiceState is VoiceState.Error) {
            Text((voiceState as VoiceState.Error).message, color = MaterialTheme.colorScheme.error)
        }
        if (speechState is SpeechState.Error) {
            Text((speechState as SpeechState.Error).message, color = MaterialTheme.colorScheme.error)
        }
        if (!voice.supported) Text("Voice input is not supported on this device", style = MaterialTheme.typography.bodyMedium)
        if (state.isLoading) CircularProgressIndicator(modifier = Modifier.padding(8.dp))
    }
}

@Composable
private fun MessageBubble(message: Message) {
    val isUser = message.role == "user"
    val background = if (isUser) MaterialTheme.colorScheme.primaryContainer
    else MaterialTheme.colorScheme.surfaceVariant
    Box(Modifier.fillMaxWidth(), contentAlignment = if (isUser) Alignment.CenterEnd else Alignment.CenterStart) {
        Card(
            colors = CardDefaults.cardColors(containerColor = background),
            shape = RoundedCornerShape(14.dp),
            border = androidx.compose.foundation.BorderStroke(
                1.dp,
                (if (isUser) NeonPink else NeonCyan).copy(alpha = 0.35f),
            ),
            modifier = Modifier.fillMaxWidth(0.86f),
        ) {
            Text(
                message.content,
                modifier = Modifier.padding(12.dp),
                color = if (isUser) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurface,
            )
        }
    }
}

private fun AppContainer.androidContext() = com.blitz.app.BlitzAppContextHolder.context
