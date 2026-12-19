package com.blitz.app.agentactivity

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.core.AppResult
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class AgentActivityUiState(
    val events: List<AgentActivityEvent> = emptyList(),
    val isLoading: Boolean = false,
    val error: String? = null,
    val expanded: Boolean = false,
)

class AgentActivityViewModel(
    private val repository: AgentActivityRepository,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(AgentActivityUiState())
    val state: StateFlow<AgentActivityUiState> = _state.asStateFlow()

    fun refresh() {
        viewModelScope.launch(dispatcher) {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val result = repository.recent()) {
                is AppResult.Success -> _state.update {
                    it.copy(events = result.value, isLoading = false)
                }
                is AppResult.Failure -> _state.update {
                    it.copy(isLoading = false, error = result.message)
                }
            }
        }
    }

    fun toggleExpanded() {
        _state.update { it.copy(expanded = !it.expanded) }
    }
}
