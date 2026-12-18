package com.blitz.app.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.Locale

sealed interface SpeechState {
    data object Idle : SpeechState
    data object Speaking : SpeechState
    data class Error(val message: String) : SpeechState
}

class SpeechController(context: Context) {
    private var tts: TextToSpeech? = null
    private var ready = false
    private val _state = MutableStateFlow<SpeechState>(SpeechState.Idle)
    val state: StateFlow<SpeechState> = _state.asStateFlow()

    init {
        tts = TextToSpeech(context.applicationContext) { status ->
            ready = status == TextToSpeech.SUCCESS
            if (ready) {
                tts?.setLanguage(Locale.getDefault())
                tts?.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        _state.value = SpeechState.Speaking
                    }
                    override fun onDone(utteranceId: String?) {
                        _state.value = SpeechState.Idle
                    }
                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        _state.value = SpeechState.Error("Speech playback failed")
                    }
                })
            } else {
                _state.value = SpeechState.Error("Speech synthesis unavailable")
            }
        }
    }

    fun speak(text: String) {
        if (!ready || text.isBlank()) return
        _state.value = SpeechState.Speaking
        tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "blitz-reply")
    }

    fun stop() {
        tts?.stop()
        _state.value = SpeechState.Idle
    }

    fun shutdown() {
        tts?.shutdown()
        tts = null
        ready = false
    }
}
