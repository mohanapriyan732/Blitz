package com.blitz.app.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.AppContainer
import com.blitz.app.core.AppResult
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class SettingsUiState(
    val email: String? = null,
    val userId: String? = null,
    val error: String? = null,
)

class SettingsViewModel(private val container: AppContainer) : ViewModel() {
    private val _state = MutableStateFlow(SettingsUiState())
    val state: StateFlow<SettingsUiState> = _state.asStateFlow()

    fun load() = viewModelScope.launch {
        when (val result = container.auth.me()) {
            is AppResult.Success -> _state.value = _state.value.copy(
                email = result.value.email,
                userId = result.value.userId,
            )
            is AppResult.Failure -> _state.value = _state.value.copy(error = result.message)
        }
    }
}
