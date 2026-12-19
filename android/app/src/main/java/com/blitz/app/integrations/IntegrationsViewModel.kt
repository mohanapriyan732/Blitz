package com.blitz.app.integrations

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Integration
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class IntegrationsUiState(
    val integrations: List<Integration> = emptyList(),
    val isLoading: Boolean = false,
    val isConnecting: Boolean = false,
    val error: String? = null,
    val status: String? = null,
    val authorizationUrl: String? = null,
)

class IntegrationsViewModel(
    private val repository: IntegrationRepository,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(IntegrationsUiState())
    val state: StateFlow<IntegrationsUiState> = _state.asStateFlow()

    private fun launch(block: suspend () -> Unit) {
        viewModelScope.launch(dispatcher) { block() }
    }

    fun load() = launch {
        _state.update { it.copy(isLoading = true, error = null) }
        when (val result = repository.list()) {
            is AppResult.Success -> _state.update {
                it.copy(integrations = result.value, isLoading = false)
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = result.message)
            }
        }
    }

    fun connect() = launch {
        _state.update { it.copy(isConnecting = true, error = null) }
        when (val result = repository.authorize()) {
            is AppResult.Success -> _state.update {
                it.copy(isConnecting = false, authorizationUrl = result.value)
            }
            is AppResult.Failure -> _state.update {
                it.copy(isConnecting = false, error = result.message)
            }
        }
    }

    /** The URL was handed to the browser; never reopen it on recomposition. */
    fun onAuthorizationOpened() {
        _state.update { it.copy(authorizationUrl = null) }
    }

    fun disconnect(id: String) = launch {
        when (val result = repository.disconnect(id)) {
            is AppResult.Success -> {
                _state.update { it.copy(status = "Google disconnected.", error = null) }
                load()
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }
}

fun integrationLabel(integration: Integration): String =
    integration.externalEmail ?: "Connected Google account"
