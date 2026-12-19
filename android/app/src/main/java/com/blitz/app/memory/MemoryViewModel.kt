package com.blitz.app.memory

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Memory
import com.blitz.app.data.model.MemoryPreferences
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class MemoryUiState(
    val items: List<Memory> = emptyList(),
    val kind: String? = null,
    val query: String = "",
    val archived: Boolean = false,
    val preferences: MemoryPreferences? = null,
    val isLoading: Boolean = false,
    val error: String? = null,
    val status: String? = null,
    val confirmClearAll: Boolean = false,
)

class MemoryViewModel(
    private val repository: MemoryRepository,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(MemoryUiState())
    val state: StateFlow<MemoryUiState> = _state.asStateFlow()

    private fun launch(block: suspend () -> Unit) {
        viewModelScope.launch(dispatcher) { block() }
    }

    fun load() = launch {
        _state.update { it.copy(isLoading = true, error = null) }
        when (
            val result = repository.list(
                kind = _state.value.kind,
                query = _state.value.query,
                archived = _state.value.archived,
            )
        ) {
            is AppResult.Success -> _state.update {
                it.copy(items = result.value.items, isLoading = false)
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = result.message)
            }
        }
    }

    fun loadPreferences() = launch {
        when (val result = repository.preferences()) {
            is AppResult.Success -> _state.update { it.copy(preferences = result.value) }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun setKind(kind: String?) {
        _state.update { it.copy(kind = kind) }
        load()
    }

    fun setQuery(query: String) {
        _state.update { it.copy(query = query) }
    }

    fun search() = load()

    fun setArchived(archived: Boolean) {
        _state.update { it.copy(archived = archived) }
        load()
    }

    fun edit(id: String, content: String, kind: String?, importance: Int?) = launch {
        when (val result = repository.update(id, content.trim(), kind, importance)) {
            is AppResult.Success -> {
                _state.update { state ->
                    state.copy(
                        items = state.items.map { if (it.id == id) result.value else it },
                        status = "Memory updated.",
                        error = null,
                    )
                }
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun archive(id: String) = launch {
        when (val result = repository.archive(id)) {
            is AppResult.Success -> {
                _state.update { it.copy(status = "Memory archived.", error = null) }
                reloadAfterMutation()
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun delete(id: String, permanent: Boolean) = launch {
        when (val result = repository.delete(id, permanent)) {
            is AppResult.Success -> {
                _state.update {
                    it.copy(
                        status = if (permanent) "Memory deleted permanently." else "Memory deleted.",
                        error = null,
                    )
                }
                reloadAfterMutation()
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun requestClearAll() {
        _state.update { it.copy(confirmClearAll = true) }
    }

    fun dismissClearAll() {
        _state.update { it.copy(confirmClearAll = false) }
    }

    fun clearAll() = launch {
        _state.update { it.copy(confirmClearAll = false) }
        when (val result = repository.clearAll()) {
            is AppResult.Success -> {
                _state.update {
                    it.copy(items = emptyList(), status = "Cleared ${result.value} memories.")
                }
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun setAutoExtraction(enabled: Boolean) = launch {
        when (val result = repository.setAutoExtraction(enabled)) {
            is AppResult.Success -> _state.update {
                it.copy(
                    preferences = result.value,
                    status = if (enabled) {
                        "Automatic memory extraction enabled."
                    } else {
                        "Automatic memory extraction disabled."
                    },
                )
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    private suspend fun reloadAfterMutation() {
        when (
            val result = repository.list(
                kind = _state.value.kind,
                query = _state.value.query,
                archived = _state.value.archived,
            )
        ) {
            is AppResult.Success -> _state.update { it.copy(items = result.value.items) }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }
}
