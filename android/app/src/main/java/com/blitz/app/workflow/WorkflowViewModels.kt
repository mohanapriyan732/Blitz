package com.blitz.app.workflow

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.AppContainer
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Approval
import com.blitz.app.data.model.Workflow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class ActivityUiState(
    val workflows: List<Workflow> = emptyList(),
    val approvals: List<Approval> = emptyList(),
    val isLoading: Boolean = false,
    val error: String? = null,
)

class ActivityViewModel(private val container: AppContainer) : ViewModel() {
    private val _state = MutableStateFlow(ActivityUiState())
    val state: StateFlow<ActivityUiState> = _state.asStateFlow()

    fun refresh() = viewModelScope.launch {
        _state.value = _state.value.copy(isLoading = true, error = null)
        val workflows = container.workflows.list()
        val approvals = container.workflows.approvals()
        _state.value = _state.value.copy(
            isLoading = false,
            workflows = (workflows as? AppResult.Success)?.value.orEmpty(),
            approvals = (approvals as? AppResult.Success)?.value.orEmpty(),
            error = (workflows as? AppResult.Failure)?.message
                ?: (approvals as? AppResult.Failure)?.message,
        )
    }
}

data class ApprovalUiState(
    val pending: List<Approval> = emptyList(),
    val isLoading: Boolean = false,
    val error: String? = null,
    val decisionError: String? = null,
    val isDeciding: Boolean = false,
)

class ApprovalViewModel(private val container: AppContainer) : ViewModel() {
    private val _state = MutableStateFlow(ApprovalUiState())
    val state: StateFlow<ApprovalUiState> = _state.asStateFlow()

    fun refresh() = viewModelScope.launch {
        _state.value = _state.value.copy(isLoading = true, error = null)
        when (val result = container.workflows.approvals()) {
            is AppResult.Success -> _state.value = _state.value.copy(
                pending = result.value, isLoading = false
            )
            is AppResult.Failure -> _state.value = _state.value.copy(
                isLoading = false, error = result.message
            )
        }
    }

    fun decide(approval: Approval, approve: Boolean) {
        if (_state.value.isDeciding) return
        _state.value = _state.value.copy(isDeciding = true, decisionError = null)
        viewModelScope.launch {
            when (val result = container.workflows.decide(approval.id, approve)) {
                is AppResult.Success -> refresh()
                is AppResult.Failure -> _state.value = _state.value.copy(decisionError = result.message)
            }
            _state.value = _state.value.copy(isDeciding = false)
        }
    }
}
