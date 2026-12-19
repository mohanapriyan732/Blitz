package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationManagerCompat
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.BuildConfig
import com.blitz.app.AppContainer
import com.blitz.app.auth.AuthViewModel
import com.blitz.app.devicecommands.CommandPollWorker
import com.blitz.app.push.NotificationPreferencesViewModel
import com.blitz.app.settings.SettingsStore
import com.blitz.app.settings.SettingsViewModel
import kotlinx.coroutines.launch

@Composable
fun SettingsScreen(
    container: AppContainer,
    onOpenNotifications: () -> Unit,
    onOpenMemory: () -> Unit,
    onOpenIntegrations: () -> Unit,
    onOpenPlanner: () -> Unit,
    onOpenProactive: () -> Unit,
    onOpenProjects: () -> Unit,
    onRequestNotificationPermission: () -> Unit,
) {
    val context = LocalContext.current
    val vm: SettingsViewModel = viewModel { SettingsViewModel(container) }
    val authVm: AuthViewModel = viewModel { AuthViewModel(container) }
    val pushVm: NotificationPreferencesViewModel =
        viewModel { NotificationPreferencesViewModel(container.pushPreferences) }
    val state by vm.state.collectAsState()
    val pushState by pushVm.state.collectAsState()
    val store = remember { SettingsStore(context) }
    val dark by store.darkThemeFlow.collectAsState(initial = true)
    val neonAnimations by store.neonAnimationsFlow.collectAsState(initial = true)
    val voiceReplies by store.voiceRepliesFlow.collectAsState(initial = false)
    val speechRate by store.speechRateFlow.collectAsState(initial = 1.0f)
    val speechLanguage by store.speechLanguageFlow.collectAsState(initial = "")
    var languageDraft by remember { mutableStateOf("") }
    val notificationsEnabled = NotificationManagerCompat.from(context).areNotificationsEnabled()
    val scope = rememberCoroutineScope()

    LaunchedEffect(speechLanguage) { languageDraft = speechLanguage }

    LaunchedEffect(Unit) {
        vm.load()
        pushVm.load()
    }

    Column(modifier = Modifier.fillMaxWidth().padding(16.dp)) {
        Text("Settings", style = MaterialTheme.typography.headlineMedium)
        Text("Account: ${state.email ?: "unknown"}")
        Text("User: ${state.userId ?: "unknown"}")
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }

        RowSwitch("Dark theme", dark) { scope.launch { store.setDarkTheme(it) } }
        RowSwitch("Neon animations", neonAnimations) {
            scope.launch { store.setNeonAnimations(it) }
        }
        RowSwitch("Spoken responses", voiceReplies) { scope.launch { store.setVoiceReplies(it) } }

        Text("Voice", style = MaterialTheme.typography.titleMedium)
        OutlinedTextField(
            value = languageDraft,
            onValueChange = { languageDraft = it },
            label = { Text("Language tag (e.g. en-US; empty = device)") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        TextButton(onClick = { scope.launch { store.setSpeechLanguage(languageDraft) } }) {
            Text("Save language")
        }
        Text("Speech rate: ${"%.1f".format(speechRate)}x")
        TextButton(onClick = { scope.launch { store.setSpeechRate(speechRate - 0.1f) } }) {
            Text("Slower")
        }
        TextButton(onClick = { scope.launch { store.setSpeechRate(speechRate + 0.1f) } }) {
            Text("Faster")
        }
        Text(
            "Voice input is push-to-talk only; the microphone is never always on.",
            style = MaterialTheme.typography.bodySmall,
        )

        TextButton(onClick = onOpenNotifications) { Text("Notifications") }
        TextButton(onClick = onOpenMemory) { Text("Memory") }
        TextButton(onClick = onOpenIntegrations) { Text("Integrations") }
        TextButton(onClick = onOpenPlanner) { Text("Plan a task") }
        TextButton(onClick = onOpenProactive) { Text("Proactive suggestions") }
        TextButton(onClick = onOpenProjects) { Text("Projects") }

        Text("Push notifications", style = MaterialTheme.typography.titleMedium)
        if (!notificationsEnabled) {
            Text(
                "Android notifications are disabled for BLITZ. Push preferences cannot " +
                    "deliver until permission is granted.",
                style = MaterialTheme.typography.bodySmall,
            )
            TextButton(onClick = onRequestNotificationPermission) {
                Text("Enable notifications")
            }
        } else {
            Text(
                "Android notifications are enabled. Preferences are stored on your account " +
                    "and apply to every device.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        pushState.preferences?.let { prefs ->
            RowSwitch("Allow push notifications", prefs.pushEnabled) { pushVm.setPushEnabled(it) }
            RowSwitch("Workflow completed", prefs.workflowCompleted) { pushVm.setWorkflowCompleted(it) }
            RowSwitch("Workflow failed", prefs.workflowFailed) { pushVm.setWorkflowFailed(it) }
            RowSwitch("Approvals", prefs.approvalRequired) { pushVm.setApprovalRequired(it) }
            RowSwitch("Automations", prefs.automation) { pushVm.setAutomation(it) }
            RowSwitch("Important system alerts", prefs.systemAlert) { pushVm.setSystemAlert(it) }
            RowSwitch("Proactive suggestions", prefs.proactive) { pushVm.setProactive(it) }
        }
        if (pushState.isLoading) Text("Loading push preferences…")
        pushState.error?.let { error ->
            Text(error, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = { pushVm.load() }) { Text("Retry") }
        }
        pushState.status?.let { Text(it, style = MaterialTheme.typography.bodySmall) }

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
