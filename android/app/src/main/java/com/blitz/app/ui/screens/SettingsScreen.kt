package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.BuildConfig
import com.blitz.app.AppContainer
import com.blitz.app.auth.AuthViewModel
import com.blitz.app.devicecommands.CommandPollWorker
import com.blitz.app.settings.SettingsStore
import com.blitz.app.settings.SettingsViewModel
import kotlinx.coroutines.launch

@Composable
fun SettingsScreen(
    container: AppContainer,
    onOpenNotifications: () -> Unit,
    onOpenMemory: () -> Unit,
    onRequestNotificationPermission: () -> Unit,
) {
    val context = LocalContext.current
    val vm: SettingsViewModel = viewModel { SettingsViewModel(container) }
    val authVm: AuthViewModel = viewModel { AuthViewModel(container) }
    val state by vm.state.collectAsState()
    val store = remember { SettingsStore(context) }
    val dark by store.darkThemeFlow.collectAsState(initial = true)
    val voiceReplies by store.voiceRepliesFlow.collectAsState(initial = false)
    val scope = rememberCoroutineScope()

    LaunchedEffect(Unit) { vm.load() }

    Column(modifier = Modifier.fillMaxWidth().padding(16.dp)) {
        Text("Settings", style = MaterialTheme.typography.headlineMedium)
        Text("Account: ${state.email ?: "unknown"}")
        Text("User: ${state.userId ?: "unknown"}")
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }

        RowSwitch("Dark theme", dark) { scope.launch { store.setDarkTheme(it) } }
        RowSwitch("Spoken responses", voiceReplies) { scope.launch { store.setVoiceReplies(it) } }

        TextButton(onClick = onOpenNotifications) { Text("Notifications") }
        TextButton(onClick = onOpenMemory) { Text("Memory") }
        TextButton(onClick = onRequestNotificationPermission) { Text("Enable notifications") }
        Text("Version ${BuildConfig.VERSION_NAME}")
        Text("Connection: ${if (BuildConfig.API_BASE_URL.startsWith("https")) "HTTPS" else "development HTTP"}")
        Button(onClick = {
            CommandPollWorker.cancel(context)
            authVm.signOut()
        }) { Text("Sign out") }
    }
}

@Composable
private fun RowSwitch(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    androidx.compose.foundation.layout.Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
    ) {
        Text(label, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
