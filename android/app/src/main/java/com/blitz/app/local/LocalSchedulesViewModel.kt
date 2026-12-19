package com.blitz.app.local

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.AppContainer
import com.blitz.app.data.local.LocalScheduleEntity
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class LocalSchedulesUiState(
    val items: List<LocalScheduleEntity> = emptyList(),
    val status: String? = null,
)

class LocalSchedulesViewModel(private val container: AppContainer) : ViewModel() {
    private val _state = MutableStateFlow(LocalSchedulesUiState())
    val state: StateFlow<LocalSchedulesUiState> = _state.asStateFlow()
    private var lastExactPermission: Boolean? = null

    fun load() = viewModelScope.launch {
        refreshItems()
    }

    /** Re-arms after returning from system settings or an exact-permission change. */
    fun onResume() = viewModelScope.launch {
        val exact = container.localPermissions.canScheduleExactAlarms()
        if (lastExactPermission == null || lastExactPermission != exact) {
            lastExactPermission = exact
            _state.value = _state.value.copy(
                status = describe(container.localSchedules.reconcile()),
            )
        }
        refreshItems()
    }

    private suspend fun refreshItems() {
        _state.value = _state.value.copy(
            items = container.localSchedules.visibleForOwner(),
        )
    }

    fun cancel(id: String) = viewModelScope.launch {
        _state.value = _state.value.copy(
            status = describe(container.localSchedules.cancelById(id)),
        )
        refreshItems()
    }

    fun pause(id: String) = viewModelScope.launch {
        _state.value = _state.value.copy(
            status = describe(container.localSchedules.pause(id)),
        )
        refreshItems()
    }

    fun resume(id: String) = viewModelScope.launch {
        _state.value = _state.value.copy(
            status = describe(container.localSchedules.resume(id)),
        )
        refreshItems()
    }

    fun retry(id: String) = viewModelScope.launch {
        _state.value = _state.value.copy(
            status = describe(container.localSchedules.retry(id)),
        )
        refreshItems()
    }

    fun postpone(id: String, deltaMillis: Long = 3_600_000L) = viewModelScope.launch {
        val item = container.localSchedules.ownedSchedule(id)
        if (item != null) {
            _state.value = _state.value.copy(
                status = describe(
                    container.localSchedules.updateTarget(id, item.targetEpochMillis + deltaMillis)
                ),
            )
        } else {
            _state.value = _state.value.copy(status = "Schedule not found.")
        }
        refreshItems()
    }

    fun resync() = viewModelScope.launch {
        _state.value = _state.value.copy(
            status = describe(container.localSchedules.reconcile()),
        )
        refreshItems()
    }

    private fun describe(result: LocalActionResult): String = when (result) {
        is LocalActionResult.Scheduled -> result.description
        is LocalActionResult.Cancelled -> result.description
        is LocalActionResult.Listed -> result.description
        is LocalActionResult.Status -> result.description
        is LocalActionResult.NeedsClarification -> result.question
        is LocalActionResult.Failed -> result.reason
    }
}
