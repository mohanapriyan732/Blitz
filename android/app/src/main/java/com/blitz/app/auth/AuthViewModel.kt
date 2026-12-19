package com.blitz.app.auth

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.blitz.app.AppContainer
import com.blitz.app.core.AppResult
import com.blitz.app.core.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class AuthViewModel(private val container: AppContainer) : ViewModel() {
    private val _signInState = MutableStateFlow<UiState<Unit>>(UiState.Idle)
    val signInState: StateFlow<UiState<Unit>> = _signInState.asStateFlow()

    val session = container.session.state

    fun signIn(email: String, password: String) {
        _signInState.value = UiState.Loading
        viewModelScope.launch {
            _signInState.value = when (val result = container.auth.signIn(email, password)) {
                is AppResult.Success -> {
                    registerDevice()
                    UiState.Success(Unit)
                }
                is AppResult.Failure -> UiState.Error(result.message, result.code)
            }
        }
    }

    private suspend fun registerDevice() {
        val name = android.os.Build.MODEL.ifBlank { "Android device" }
        val result = container.auth.registerDevice(name, android.os.Build.VERSION.SDK_INT)
        if (result is AppResult.Success) {
            container.session.saveDeviceId(result.value.id)
        }
        // Best effort: without Firebase configuration this is a no-op.
        container.pushTokens.sync()
    }

    fun signOut() = viewModelScope.launch {
        container.auth.signOut(container.session.deviceId())
        container.session.clear()
    }

    fun resetSignIn() { _signInState.value = UiState.Idle }
}
