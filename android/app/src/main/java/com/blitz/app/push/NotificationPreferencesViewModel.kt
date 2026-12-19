package com.blitz.app.push

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.NotificationPreferences
import com.blitz.app.data.model.NotificationPreferencesUpdate
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class NotificationPreferencesUiState(
    val preferences: NotificationPreferences? = null,
    val isLoading: Boolean = false,
    val error: String? = null,
    val status: String? = null,
)

/** Server-side preferences, consistent across devices. Android permission is separate. */
class NotificationPreferencesViewModel(
    private val repository: NotificationPreferencesRepository,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(NotificationPreferencesUiState())
    val state: StateFlow<NotificationPreferencesUiState> = _state.asStateFlow()

    fun load() {
        viewModelScope.launch(dispatcher) {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val result = repository.get()) {
                is AppResult.Success -> _state.update {
                    it.copy(preferences = result.value, isLoading = false)
                }
                is AppResult.Failure -> _state.update {
                    it.copy(isLoading = false, error = result.message)
                }
            }
        }
    }

    fun setPushEnabled(value: Boolean) =
        patch(NotificationPreferencesUpdate(pushEnabled = value), "Push notifications updated.")

    fun setWorkflowCompleted(value: Boolean) =
        patch(NotificationPreferencesUpdate(workflowCompleted = value), "Workflow completion updated.")

    fun setWorkflowFailed(value: Boolean) =
        patch(NotificationPreferencesUpdate(workflowFailed = value), "Workflow failure updated.")

    fun setApprovalRequired(value: Boolean) =
        patch(NotificationPreferencesUpdate(approvalRequired = value), "Approval notifications updated.")

    fun setAutomation(value: Boolean) =
        patch(NotificationPreferencesUpdate(automation = value), "Automation notifications updated.")

    fun setSystemAlert(value: Boolean) =
        patch(NotificationPreferencesUpdate(systemAlert = value), "System alerts updated.")

    fun setProactive(value: Boolean) =
        patch(NotificationPreferencesUpdate(proactive = value), "Proactive notifications updated.")

    private fun patch(update: NotificationPreferencesUpdate, message: String) {
        viewModelScope.launch(dispatcher) {
            when (val result = repository.update(update)) {
                is AppResult.Success -> _state.update {
                    it.copy(preferences = result.value, status = message, error = null)
                }
                is AppResult.Failure -> _state.update { it.copy(error = result.message) }
            }
        }
    }
}
