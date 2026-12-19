package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.proactive.ProactiveViewModel

@Composable
fun ProactiveScreen(container: AppContainer) {
    val vm: ProactiveViewModel = viewModel { ProactiveViewModel(container.proactive) }
    val state by vm.state.collectAsState()

    LaunchedEffect(Unit) { vm.load() }

    Column(
        modifier = Modifier.fillMaxWidth().padding(12.dp).verticalScroll(rememberScrollState())
    ) {
        Text("Proactive suggestions", style = MaterialTheme.typography.headlineMedium)
        Text(
            "Grounded reminders about approvals, workflows, goals and calendar " +
                "conflicts. Suggestions never perform actions on their own.",
            style = MaterialTheme.typography.bodySmall,
        )

        state.preferences?.let { prefs ->
            RowSwitch("Proactive intelligence", prefs.enabled, vm::setEnabled)
            RowSwitch("Calendar", prefs.calendarSuggestions, vm::setCalendar)
            RowSwitch("Approvals", prefs.approvalSuggestions, vm::setApprovals)
            RowSwitch("Workflows and automations", prefs.workflowSuggestions, vm::setWorkflow)
            RowSwitch("Goals and projects", prefs.goalSuggestions, vm::setGoals)
            Text("Quiet hours (device pushes are silent, suggestions are still saved)")
            Row {
                OutlinedTextField(
                    value = state.quietStart,
                    onValueChange = vm::setQuietStart,
                    label = { Text("From") },
                    singleLine = true,
                    modifier = Modifier.weight(1f).padding(end = 4.dp),
                )
                OutlinedTextField(
                    value = state.quietEnd,
                    onValueChange = vm::setQuietEnd,
                    label = { Text("To") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
            }
            TextButton(onClick = vm::saveQuietHours) { Text("Save quiet hours") }
            Text(
                "Daily push cap: ${prefs.maxPerDay}",
                style = MaterialTheme.typography.bodySmall,
            )
        }

        Row {
            TextButton(onClick = vm::load) { Text("Refresh") }
        }
        state.status?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        state.error?.let { error ->
            Text(error, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = vm::load) { Text("Retry") }
        }
        if (state.isLoading) Text("Loading…")

        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            state.suggestions.forEach { suggestion ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(suggestion.title, style = MaterialTheme.typography.titleMedium)
                        Text(suggestion.body)
                        Text(
                            "${suggestion.category.replace('_', ' ')} · ${suggestion.reason}",
                            style = MaterialTheme.typography.bodySmall,
                        )
                        TextButton(onClick = { vm.dismiss(suggestion.id) }) { Text("Dismiss") }
                    }
                }
            }
        }
        if (!state.isLoading && state.suggestions.isEmpty()) {
            Text("No suggestions right now.")
        }
    }
}

@Composable
private fun RowSwitch(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
