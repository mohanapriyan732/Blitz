package com.blitz.app.proactive

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.ProactivePreferences
import com.blitz.app.data.model.ProactivePreferencesUpdate
import com.blitz.app.data.model.ProactiveSuggestion
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class ProactiveUiState(
    val suggestions: List<ProactiveSuggestion> = emptyList(),
    val preferences: ProactivePreferences? = null,
    val quietStart: String = "",
    val quietEnd: String = "",
    val isLoading: Boolean = false,
    val error: String? = null,
    val status: String? = null,
)

class ProactiveViewModel(
    private val repository: ProactiveRepository,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(ProactiveUiState())
    val state: StateFlow<ProactiveUiState> = _state.asStateFlow()

    private fun launch(block: suspend () -> Unit) {
        viewModelScope.launch(dispatcher) { block() }
    }

    private fun applyPreferences(preferences: ProactivePreferences) {
        _state.update {
            it.copy(
                preferences = preferences,
                quietStart = preferences.quietHoursStart?.take(5).orEmpty(),
                quietEnd = preferences.quietHoursEnd?.take(5).orEmpty(),
            )
        }
    }

    fun load() = launch {
        _state.update { it.copy(isLoading = true, error = null) }
        when (val suggestions = repository.suggestions()) {
            is AppResult.Success -> _state.update {
                it.copy(suggestions = suggestions.value, isLoading = false)
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = suggestions.message)
            }
        }
        when (val preferences = repository.preferences()) {
            is AppResult.Success -> applyPreferences(preferences.value)
            is AppResult.Failure -> _state.update { it.copy(error = preferences.message) }
        }
    }

    fun dismiss(id: String) = launch {
        when (val result = repository.dismiss(id)) {
            is AppResult.Success -> _state.update {
                it.copy(
                    suggestions = it.suggestions.filterNot { suggestion -> suggestion.id == id },
                    status = "Suggestion dismissed.",
                )
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun setEnabled(value: Boolean) = patch(ProactivePreferencesUpdate(enabled = value))
    fun setCalendar(value: Boolean) = patch(ProactivePreferencesUpdate(calendarSuggestions = value))
    fun setApprovals(value: Boolean) = patch(ProactivePreferencesUpdate(approvalSuggestions = value))
    fun setWorkflow(value: Boolean) = patch(ProactivePreferencesUpdate(workflowSuggestions = value))
    fun setGoals(value: Boolean) = patch(ProactivePreferencesUpdate(goalSuggestions = value))

    fun setQuietStart(value: String) {
        _state.update { it.copy(quietStart = value) }
    }

    fun setQuietEnd(value: String) {
        _state.update { it.copy(quietEnd = value) }
    }

    fun saveQuietHours() = launch {
        val start = _state.value.quietStart.trim()
        val end = _state.value.quietEnd.trim()
        val pattern = Regex("^\\d{2}:\\d{2}$")
        if (!pattern.matches(start) || !pattern.matches(end)) {
            _state.update { it.copy(error = "Use HH:MM for quiet hours.") }
            return@launch
        }
        when (
            val result = repository.updatePreferences(
                ProactivePreferencesUpdate(quietHoursStart = start, quietHoursEnd = end)
            )
        ) {
            is AppResult.Success -> {
                applyPreferences(result.value)
                _state.update { it.copy(status = "Quiet hours saved.", error = null) }
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    private fun patch(update: ProactivePreferencesUpdate) {
        launch {
            when (val result = repository.updatePreferences(update)) {
                is AppResult.Success -> {
                    applyPreferences(result.value)
                    _state.update { it.copy(error = null) }
                }
                is AppResult.Failure -> _state.update { it.copy(error = result.message) }
            }
        }
    }
}
