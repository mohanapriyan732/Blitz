package com.blitz.app.settings

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore("blitz_preferences")

class SettingsStore(private val context: Context) {
    private val darkTheme = booleanPreferencesKey("dark_theme")
    private val voiceReplies = booleanPreferencesKey("voice_replies")

    val darkThemeFlow: Flow<Boolean> = context.dataStore.data.map { it[darkTheme] ?: true }
    val voiceRepliesFlow: Flow<Boolean> = context.dataStore.data.map { it[voiceReplies] ?: false }

    suspend fun setDarkTheme(enabled: Boolean) = context.dataStore.edit { it[darkTheme] = enabled }
    suspend fun setVoiceReplies(enabled: Boolean) = context.dataStore.edit { it[voiceReplies] = enabled }
}
