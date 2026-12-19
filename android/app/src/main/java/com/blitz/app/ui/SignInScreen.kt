package com.blitz.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.auth.AuthViewModel
import com.blitz.app.core.UiState
import com.blitz.app.ui.neon.BlitzWordmark
import com.blitz.app.ui.neon.RainBackground
import com.blitz.app.ui.neon.rememberSystemAnimationsEnabled

@Composable
fun BrandHeader() {
    BlitzWordmark(fontSize = 40.sp)
}

@Composable
fun SignInScreen(container: AppContainer) {
    val vm: AuthViewModel = viewModel { AuthViewModel(container) }
    val state by vm.signInState.collectAsState()
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }

    Box(modifier = Modifier.fillMaxSize()) {
        RainBackground(
            modifier = Modifier.fillMaxSize(),
            enabled = rememberSystemAnimationsEnabled(),
        )
        Column(
            modifier = Modifier.fillMaxSize().padding(24.dp),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
        BrandHeader()
        Spacer(Modifier.height(8.dp))
        Text("Your personal AI command centre", style = MaterialTheme.typography.bodyMedium)
        Spacer(Modifier.height(40.dp))
        OutlinedTextField(
            value = email,
            onValueChange = { email = it },
            label = { Text("Email") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(12.dp))
        OutlinedTextField(
            value = password,
            onValueChange = { password = it },
            label = { Text("Password") },
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(24.dp))
        Button(
            onClick = { vm.signIn(email.trim(), password) },
            enabled = email.isNotBlank() && password.isNotBlank() && state !is UiState.Loading,
            modifier = Modifier.fillMaxWidth(),
        ) {
            if (state is UiState.Loading) CircularProgressIndicator()
            else Text("Sign in")
        }
        val error = (state as? UiState.Error)?.message
        if (error != null) {
            Spacer(Modifier.height(12.dp))
            Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
        }
        }
    }
}
