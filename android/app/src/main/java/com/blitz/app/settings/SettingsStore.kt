package com.blitz.app.settings

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.floatPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore("blitz_preferences")

class SettingsStore(private val context: Context) {
    private val darkTheme = booleanPreferencesKey("dark_theme")
    private val voiceReplies = booleanPreferencesKey("voice_replies")
    private val speechRate = floatPreferencesKey("speech_rate")
    private val speechLanguage = stringPreferencesKey("speech_language")
    private val neonAnimations = booleanPreferencesKey("neon_animations")

    val darkThemeFlow: Flow<Boolean> = context.dataStore.data.map { it[darkTheme] ?: true }
    val voiceRepliesFlow: Flow<Boolean> = context.dataStore.data.map { it[voiceReplies] ?: false }
    val speechRateFlow: Flow<Float> = context.dataStore.data.map { it[speechRate] ?: 1.0f }
    val speechLanguageFlow: Flow<String> = context.dataStore.data.map { it[speechLanguage] ?: "" }
    val neonAnimationsFlow: Flow<Boolean> = context.dataStore.data.map { it[neonAnimations] ?: true }

    suspend fun setDarkTheme(enabled: Boolean) = context.dataStore.edit { it[darkTheme] = enabled }
    suspend fun setVoiceReplies(enabled: Boolean) = context.dataStore.edit { it[voiceReplies] = enabled }
    suspend fun setNeonAnimations(enabled: Boolean) = context.dataStore.edit {
        it[neonAnimations] = enabled
    }
    suspend fun setSpeechRate(rate: Float) = context.dataStore.edit {
        it[speechRate] = rate.coerceIn(0.5f, 2.0f)
    }
    suspend fun setSpeechLanguage(tag: String) = context.dataStore.edit {
        it[speechLanguage] = tag.trim()
    }
}
