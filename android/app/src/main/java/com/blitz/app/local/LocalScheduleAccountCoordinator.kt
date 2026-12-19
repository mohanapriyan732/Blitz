package com.blitz.app.local

import com.blitz.app.auth.SessionState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/**
 * Applies the single-active-owner policy whenever the signed-in account
 * changes. Reconciliation is idempotent, so repeated or duplicate session
 * events are harmless.
 */
class LocalScheduleAccountCoordinator(
    private val sessionState: StateFlow<SessionState>,
    private val repository: LocalScheduleRepository,
    private val scope: CoroutineScope,
) {
    fun start(): Job = scope.launch {
        sessionState
            .map { ownerOf(it) }
            .distinctUntilChanged()
            .collect { repository.reconcile() }
    }

    companion object {
        fun ownerOf(state: SessionState): String = when (state) {
            is SessionState.SignedIn -> state.userId.ifBlank { LOCAL_OWNER }
            SessionState.SignedOut -> LOCAL_OWNER
        }

        const val LOCAL_OWNER = "local"
    }
}
