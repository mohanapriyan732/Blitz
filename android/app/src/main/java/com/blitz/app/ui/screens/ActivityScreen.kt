package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.workflow.ActivityViewModel

@Composable
fun ActivityScreen(container: AppContainer) {
    val vm: ActivityViewModel = viewModel { ActivityViewModel(container) }
    val state by vm.state.collectAsState()
    LaunchedEffect(Unit) { vm.refresh() }

    Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
        Text("Activity", style = MaterialTheme.typography.headlineMedium)
        TextButton(onClick = { vm.refresh() }) { Text("Refresh") }
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        LazyColumn(verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(8.dp)) {
            items(state.workflows, key = { it.id }) { workflow ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(workflow.title.ifBlank { "Workflow" }, style = MaterialTheme.typography.titleMedium)
                        Text("Status: ${workflow.status}")
                        Text("Steps: ${workflow.stepCount}")
                        workflow.steps.forEach { step ->
                            Text("  ${step.sequenceNumber}. ${step.toolId} — ${step.status}")
                        }
                    }
                }
            }
        }
        if (state.workflows.isEmpty() && !state.isLoading) Text("No workflows yet.")
    }
}
