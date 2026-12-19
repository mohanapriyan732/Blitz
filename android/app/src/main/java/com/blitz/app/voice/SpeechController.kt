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

/**
 * Local text-to-speech. Supports streaming enqueueing for SSE replies and
 * explicit stop (barge-in). Playback failure never blocks text chat.
 */
class SpeechController(context: Context) {
    private var tts: TextToSpeech? = null
    private var ready = false
    private var pending = 0
    private var utterance = 0
    private var languageTag: String? = null
    private var rate = 1.0f
    private val _state = MutableStateFlow<SpeechState>(SpeechState.Idle)
    val state: StateFlow<SpeechState> = _state.asStateFlow()

    init {
        tts = TextToSpeech(context.applicationContext) { status ->
            ready = status == TextToSpeech.SUCCESS
            if (ready) {
                applyConfiguration()
                tts?.setOnUtteranceProgressListener(
                    object : android.speech.tts.UtteranceProgressListener() {
                        override fun onStart(utteranceId: String?) {
                            _state.value = SpeechState.Speaking
                        }

                        override fun onDone(utteranceId: String?) = complete()

                        @Deprecated("Deprecated in Java")
                        override fun onError(utteranceId: String?) {
                            complete(failed = true)
                        }

                        override fun onError(utteranceId: String?, errorCode: Int) {
                            complete(failed = true)
                        }
                    }
                )
            } else {
                _state.value = SpeechState.Error("Speech synthesis unavailable")
            }
        }
    }

    /** Locale and rate are user settings; unsupported locales are reported. */
    fun configure(languageTag: String?, speechRate: Float) {
        this.languageTag = languageTag?.takeIf { it.isNotBlank() }
        rate = speechRate
        if (ready) applyConfiguration()
    }

    private fun applyConfiguration() {
        val locale = languageTag?.let(Locale::forLanguageTag) ?: Locale.getDefault()
        val result = tts?.setLanguage(locale)
        if (result == TextToSpeech.LANG_MISSING_DATA || result == TextToSpeech.LANG_NOT_SUPPORTED) {
            _state.value = SpeechState.Error("Voice language is not installed on this device")
        }
        tts?.setSpeechRate(rate.coerceIn(0.5f, 2.0f))
    }

    /** Replaces the queue (used for whole replies and re-speak). */
    fun speak(text: String) {
        if (!ready || text.isBlank()) return
        pending = 1
        _state.value = SpeechState.Speaking
        tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "blitz-${utterance++}")
    }

    /** Appends a streaming sentence without cutting off the current one. */
    fun enqueue(text: String) {
        if (!ready || text.isBlank()) return
        pending += 1
        _state.value = SpeechState.Speaking
        tts?.speak(text, TextToSpeech.QUEUE_ADD, null, "blitz-${utterance++}")
    }

    fun stop() {
        pending = 0
        tts?.stop()
        _state.value = SpeechState.Idle
    }

    private fun complete(failed: Boolean = false) {
        pending = (pending - 1).coerceAtLeast(0)
        if (failed) {
            _state.value = SpeechState.Error("Speech playback failed")
        } else if (pending == 0) {
            _state.value = SpeechState.Idle
        }
    }

    fun shutdown() {
        tts?.shutdown()
        tts = null
        ready = false
        pending = 0
    }
}
