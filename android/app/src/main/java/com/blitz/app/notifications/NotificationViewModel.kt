package com.blitz.app.notifications

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.AppContainer
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.AppNotification
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class NotificationUiState(
    val items: List<AppNotification> = emptyList(),
    val isLoading: Boolean = false,
    val error: String? = null,
)

class NotificationViewModel(private val container: AppContainer) : ViewModel() {
    private val _state = MutableStateFlow(NotificationUiState())
    val state: StateFlow<NotificationUiState> = _state.asStateFlow()

    fun refresh() = viewModelScope.launch {
        _state.value = _state.value.copy(isLoading = true, error = null)
        when (val result = container.notifications.list()) {
            is AppResult.Success -> _state.value = _state.value.copy(
                items = result.value, isLoading = false
            )
            is AppResult.Failure -> _state.value = _state.value.copy(
                isLoading = false, error = result.message
            )
        }
    }

    fun markRead(id: String) = viewModelScope.launch {
        when (val result = container.notifications.markRead(id)) {
            is AppResult.Success -> _state.value = _state.value.copy(
                items = _state.value.items.map { if (it.id == id) result.value else it }
            )
            is AppResult.Failure -> _state.value = _state.value.copy(error = result.message)
        }
    }

    fun markAllRead() = viewModelScope.launch {
        when (val result = container.notifications.markAllRead()) {
            is AppResult.Success -> refresh()
            is AppResult.Failure -> _state.value = _state.value.copy(error = result.message)
        }
    }
}
