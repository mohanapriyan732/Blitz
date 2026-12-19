package com.blitz.app.projects

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Project
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class ProjectsUiState(
    val projects: List<Project> = emptyList(),
    val selected: Project? = null,
    val isLoading: Boolean = false,
    val error: String? = null,
    val status: String? = null,
    val title: String = "",
    val goal: String = "",
    val criteria: String = "",
    val taskTitle: String = "",
    val taskKind: String = "manual",
    val note: String = "",
    val confirmCancel: Boolean = false,
)

class ProjectsViewModel(
    private val repository: ProjectsRepository,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(ProjectsUiState())
    val state: StateFlow<ProjectsUiState> = _state.asStateFlow()

    private fun launch(block: suspend () -> Unit) {
        viewModelScope.launch(dispatcher) { block() }
    }

    fun load() = launch {
        _state.update { it.copy(isLoading = true, error = null) }
        when (val result = repository.list()) {
            is AppResult.Success -> _state.update {
                it.copy(projects = result.value, isLoading = false)
            }
            is AppResult.Failure -> _state.update {
                it.copy(isLoading = false, error = result.message)
            }
        }
    }

    fun open(id: String) = launch {
        when (val result = repository.get(id)) {
            is AppResult.Success -> _state.update {
                it.copy(selected = result.value, error = null)
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }

    fun close() {
        _state.update { it.copy(selected = null, status = null, note = "") }
    }

    fun setTitle(value: String) = _state.update { it.copy(title = value) }
    fun setGoal(value: String) = _state.update { it.copy(goal = value) }
    fun setCriteria(value: String) = _state.update { it.copy(criteria = value) }
    fun setTaskTitle(value: String) = _state.update { it.copy(taskTitle = value) }
    fun setTaskKind(value: String) = _state.update { it.copy(taskKind = value) }
    fun setNote(value: String) = _state.update { it.copy(note = value) }
    fun requestCancel() = _state.update { it.copy(confirmCancel = true) }
    fun dismissCancel() = _state.update { it.copy(confirmCancel = false) }

    fun create() = launch {
        val state = _state.value
        if (state.title.isBlank() || state.goal.length < 3) {
            _state.update { it.copy(error = "A title and a goal (3+ chars) are required.") }
            return@launch
        }
        apply(repository.create(state.title.trim(), state.goal.trim(), state.criteria.trim())) {
            _state.update {
                it.copy(title = "", goal = "", criteria = "", status = "Project created.")
            }
            load()
        }
    }

    fun addTask() = launch {
        val project = _state.value.selected ?: return@launch
        val title = _state.value.taskTitle.trim()
        if (title.isBlank()) {
            _state.update { it.copy(error = "Task title is required.") }
            return@launch
        }
        apply(repository.addTask(project.id, title, _state.value.taskKind)) {
            _state.update { it.copy(taskTitle = "", status = "Task added.") }
        }
    }

    fun approveTask(taskId: String) = mutate { repository.approveTask(it, taskId) }
    fun completeTask(taskId: String) = mutate {
        repository.completeTask(it, taskId, _state.value.note.trim().ifBlank { "Completed by user." })
    }
    fun retryTask(taskId: String) = mutate { repository.retryTask(it, taskId) }
    fun pause() = mutate { repository.pause(it) }
    fun resume() = mutate { repository.resume(it) }
    fun verify() = mutate { repository.verify(it, _state.value.note.trim()) }
    fun addNote() = mutate { repository.addNote(it, _state.value.note.trim()) }

    fun cancel() = launch {
        _state.update { it.copy(confirmCancel = false) }
        mutateBlock { repository.cancel(it) }
    }

    private fun mutate(block: suspend (String) -> AppResult<Project>) = launch {
        mutateBlock(block)
    }

    private suspend fun mutateBlock(block: suspend (String) -> AppResult<Project>) {
        val project = _state.value.selected ?: return
        apply(block(project.id)) { _state.update { it.copy(note = "") } }
    }

    private suspend fun apply(
        result: AppResult<Project>,
        onSuccess: suspend () -> Unit,
    ) {
        when (result) {
            is AppResult.Success -> {
                _state.update { it.copy(selected = result.value, error = null) }
                onSuccess()
            }
            is AppResult.Failure -> _state.update { it.copy(error = result.message) }
        }
    }
}
