package com.blitz.app.planning

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.PlanDraft
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class PlanningUiState(
    val request: String = "",
    val draft: PlanDraft? = null,
    val answers: List<String> = emptyList(),
    val isLoading: Boolean = false,
    val error: String? = null,
    val status: String? = null,
)

class PlanningViewModel(
    private val repository: PlanningRepository,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(PlanningUiState())
    val state: StateFlow<PlanningUiState> = _state.asStateFlow()

    private fun launch(block: suspend () -> Unit) {
        viewModelScope.launch(dispatcher) { block() }
    }

    fun setRequest(value: String) {
        _state.update { it.copy(request = value) }
    }

    fun preview() = launch {
        _state.update { it.copy(isLoading = true, error = null, status = null) }
        when (val result = repository.preview(_state.value.request.trim())) {
            is AppResult.Success -> _state.update {
                it.copy(
                    isLoading = false,
                    draft = result.value,
                    answers = List(result.value.plan.questions.size) { "" },
                )
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = result.message)
            }
        }
    }

    fun setAnswer(index: Int, value: String) {
        _state.update { state ->
            val answers = state.answers.toMutableList()
            if (index in answers.indices) {
                answers[index] = value
            } else if (index == answers.size) {
                answers.add(value)
            }
            state.copy(answers = answers)
        }
    }

    fun clarify() = launch {
        val draft = _state.value.draft ?: return@launch
        _state.update { it.copy(isLoading = true, error = null) }
        when (val result = repository.clarify(draft.id, _state.value.answers)) {
            is AppResult.Success -> _state.update {
                it.copy(
                    isLoading = false,
                    draft = result.value,
                    answers = List(result.value.plan.questions.size) { "" },
                )
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = result.message)
            }
        }
    }

    fun execute() = launch {
        val draft = _state.value.draft ?: return@launch
        _state.update { it.copy(isLoading = true, error = null) }
        when (val result = repository.execute(draft.id)) {
            is AppResult.Success -> _state.update {
                it.copy(
                    isLoading = false,
                    draft = it.draft?.copy(status = "executed"),
                    status = "Plan started (execution ${result.value.execution.status}).",
                )
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = result.message)
            }
        }
    }

    fun discard() = launch {
        val draft = _state.value.draft ?: return@launch
        when (val result = repository.discard(draft.id)) {
            is AppResult.Success -> _state.update {
                it.copy(draft = null, answers = emptyList(), status = "Plan discarded.")
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun load(id: String) = launch {
        _state.update { it.copy(isLoading = true, error = null) }
        when (val result = repository.get(id)) {
            is AppResult.Success -> _state.update {
                it.copy(
                    isLoading = false,
                    draft = result.value,
                    answers = List(result.value.plan.questions.size) { "" },
                )
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = result.message)
            }
        }
    }
}
