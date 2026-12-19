package com.blitz.app.voice

import android.content.Context
import android.content.Intent
import android.os.Build
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

sealed interface VoiceState {
    data object Idle : VoiceState
    data object Listening : VoiceState
    data class Partial(val text: String) : VoiceState
    data object Processing : VoiceState
    data class Result(val text: String) : VoiceState
    data class Error(val message: String) : VoiceState
}

/**
 * Explicit push-to-talk recognition. No always-listening behavior, no wake word.
 *
 * Whether recognition runs on-device or in the cloud is decided by Android's
 * recognizer; `usesOnDeviceRecognition` reports what is known and the request
 * prefers on-device when the platform offers it.
 */
class VoiceController(context: Context) {
    private val appContext = context.applicationContext
    private val recognizer: SpeechRecognizer? =
        if (SpeechRecognizer.isRecognitionAvailable(appContext)) {
            SpeechRecognizer.createSpeechRecognizer(appContext)
        } else null

    private val _state = MutableStateFlow<VoiceState>(VoiceState.Idle)
    val state: StateFlow<VoiceState> = _state.asStateFlow()

    val supported: Boolean get() = recognizer != null

    val usesOnDeviceRecognition: Boolean
        get() = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
            SpeechRecognizer.isOnDeviceRecognitionAvailable(appContext)

    init {
        recognizer?.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: android.os.Bundle?) {
                _state.value = VoiceState.Listening
            }
            override fun onBeginningOfSpeech() = Unit
            override fun onRmsChanged(rmsdB: Float) = Unit
            override fun onBufferReceived(buffer: ByteArray?) = Unit
            override fun onEndOfSpeech() {
                // The utterance ended; results are still pending.
                _state.value = VoiceState.Processing
            }
            override fun onError(error: Int) {
                _state.value = VoiceState.Error(
                    when (error) {
                        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ->
                            "Microphone permission is required"
                        SpeechRecognizer.ERROR_NO_MATCH -> "No speech recognized"
                        SpeechRecognizer.ERROR_NETWORK,
                        SpeechRecognizer.ERROR_NETWORK_TIMEOUT ->
                            "Voice service unavailable; text chat still works"
                        SpeechRecognizer.ERROR_AUDIO -> "Microphone error"
                        else -> "Voice recognition failed"
                    }
                )
            }
            override fun onResults(results: android.os.Bundle?) {
                val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull().orEmpty()
                _state.value = if (text.isBlank()) VoiceState.Error("No speech recognized")
                else VoiceState.Result(text)
            }
            override fun onPartialResults(partialResults: android.os.Bundle?) {
                val text = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull().orEmpty()
                if (text.isNotBlank()) _state.value = VoiceState.Partial(text)
            }
            override fun onEvent(eventType: Int, params: android.os.Bundle?) = Unit
        })
    }

    fun start(languageTag: String? = null) {
        val engine = recognizer ?: run {
            _state.value = VoiceState.Error("Voice recognition is not supported on this device")
            return
        }
        _state.value = VoiceState.Listening
        engine.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak to BLITZ")
            languageTag?.takeIf { it.isNotBlank() }?.let {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, it)
            }
            if (usesOnDeviceRecognition) {
                // Prefer local processing; the OS may still choose otherwise.
                putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
            }
            // Turn-detection hints; support depends on the recognizer.
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 900L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 700L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 1_000L)
        })
    }

    fun stop() = recognizer?.stopListening()

    fun cancel() {
        recognizer?.cancel()
        _state.value = VoiceState.Idle
    }

    fun reset() {
        _state.value = VoiceState.Idle
    }

    fun destroy() {
        recognizer?.destroy()
        _state.value = VoiceState.Idle
    }
}
