package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.data.model.Approval
import com.blitz.app.workflow.ApprovalViewModel

@Composable
fun ApprovalsScreen(container: AppContainer) {
    val vm: ApprovalViewModel = viewModel { ApprovalViewModel(container) }
    val state by vm.state.collectAsState()
    var confirming: Approval? by remember { mutableStateOf(null) }
    LaunchedEffect(Unit) { vm.refresh() }

    Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
        Text("Approvals", style = MaterialTheme.typography.headlineMedium)
        TextButton(onClick = { vm.refresh() }) { Text("Refresh") }
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        state.decisionError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(state.pending, key = { it.id }) { approval ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(approval.actionSummary, style = MaterialTheme.typography.titleMedium)
                        Text("Tool: ${approval.toolId} v${approval.toolVersion}")
                        Text("Argument hash: ${approval.argumentHash.take(16)}…")
                        Text("Expires: ${approval.expiresAt}")
                        Row {
                            Button(
                                onClick = { confirming = approval },
                                enabled = !state.isDeciding,
                            ) { Text("Approve") }
                            OutlinedButton(
                                onClick = { vm.decide(approval, false) },
                                enabled = !state.isDeciding,
                                modifier = Modifier.padding(start = 8.dp),
                            ) { Text("Reject") }
                        }
                    }
                }
            }
        }
        if (state.pending.isEmpty() && !state.isLoading) Text("Nothing needs approval.")
    }

    confirming?.let { approval ->
        AlertDialog(
            onDismissRequest = { confirming = null },
            title = { Text("Approve sensitive action?") },
            text = { Text("This will allow: ${approval.actionSummary}\nTool: ${approval.toolId}") },
            confirmButton = {
                Button(onClick = {
                    vm.decide(approval, true)
                    confirming = null
                }) { Text("Approve") }
            },
            dismissButton = { TextButton(onClick = { confirming = null }) { Text("Cancel") } },
        )
    }
}
