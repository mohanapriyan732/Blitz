package com.blitz.app.ui.screens

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.data.model.Integration
import com.blitz.app.integrations.IntegrationsViewModel
import com.blitz.app.integrations.integrationLabel

@Composable
fun IntegrationsScreen(container: AppContainer) {
    val vm: IntegrationsViewModel = viewModel { IntegrationsViewModel(container.integrations) }
    val state by vm.state.collectAsState()
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    var confirmDisconnect by remember { mutableStateOf<Integration?>(null) }

    LaunchedEffect(Unit) { vm.load() }
    // Returning from the browser (or the blitz:// return link) refreshes state.
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) vm.load()
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    LaunchedEffect(state.authorizationUrl) {
        val url = state.authorizationUrl ?: return@LaunchedEffect
        if (url.startsWith("https://")) {
            runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
        }
        vm.onAuthorizationOpened()
    }

    Column(
        modifier = Modifier.fillMaxWidth().padding(12.dp).verticalScroll(rememberScrollState())
    ) {
        Text("Integrations", style = MaterialTheme.typography.headlineMedium)
        Text(
            "Connect Google to let BLITZ read your calendar and email, and to " +
                "prepare drafts. Sending email and cancelling events always " +
                "require your approval.",
            style = MaterialTheme.typography.bodySmall,
        )
        TextButton(onClick = { vm.load() }) { Text("Refresh") }

        state.status?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        state.error?.let { error ->
            Text(error, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = { vm.load() }) { Text("Retry") }
        }
        if (state.isLoading) Text("Loading…")

        if (state.integrations.isEmpty() && !state.isLoading) {
            Text("No connected accounts.")
        }
        state.integrations.forEach { integration ->
            Card(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Column(Modifier.padding(12.dp)) {
                    Text("Google", style = MaterialTheme.typography.titleMedium)
                    Text(integrationLabel(integration))
                    Text("Status: ${integration.status}", style = MaterialTheme.typography.bodySmall)
                    TextButton(onClick = { confirmDisconnect = integration }) {
                        Text("Disconnect")
                    }
                }
            }
        }
        if (state.integrations.none { it.provider == "google" }) {
            Button(
                enabled = !state.isConnecting,
                onClick = vm::connect,
            ) { Text(if (state.isConnecting) "Connecting…" else "Connect Google") }
        }
        Text(
            "OAuth runs in your browser. BLITZ never receives your Google password, " +
                "and tokens are stored encrypted on the server.",
            style = MaterialTheme.typography.bodySmall,
        )
    }

    confirmDisconnect?.let { integration ->
        AlertDialog(
            onDismissRequest = { confirmDisconnect = null },
            title = { Text("Disconnect Google?") },
            text = {
                Text(
                    "BLITZ will lose access to this account's calendar and email. " +
                        "Existing memories are not affected."
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    vm.disconnect(integration.id)
                    confirmDisconnect = null
                }) { Text("Disconnect") }
            },
            dismissButton = {
                TextButton(onClick = { confirmDisconnect = null }) { Text("Cancel") }
            },
        )
    }
}
