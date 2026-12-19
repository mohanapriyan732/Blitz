package com.blitz.app.ui.screens

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.data.model.Memory
import com.blitz.app.memory.MemoryViewModel
import kotlin.math.roundToInt

private val KINDS = listOf(
    null to "All",
    "preference" to "Preferences",
    "fact" to "Facts",
    "goal" to "Goals",
    "project" to "Projects",
    "instruction" to "Instructions",
    "episodic" to "Episodic",
)

@Composable
fun MemoryScreen(container: AppContainer) {
    val vm: MemoryViewModel = viewModel { MemoryViewModel(container.memories) }
    val state by vm.state.collectAsState()
    var editing by remember { mutableStateOf<Memory?>(null) }
    var deleting by remember { mutableStateOf<Memory?>(null) }

    LaunchedEffect(Unit) {
        vm.load()
        vm.loadPreferences()
    }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp)) {
        Text("Memory", style = MaterialTheme.typography.headlineMedium)
        state.preferences?.let { preferences ->
            Row(
                modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text("Automatic memory")
                    Text(
                        "Remember durable details from conversations.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                Switch(
                    checked = preferences.autoExtraction,
                    onCheckedChange = vm::setAutoExtraction,
                )
            }
        }
        OutlinedTextField(
            value = state.query,
            onValueChange = vm::setQuery,
            label = { Text("Search memories") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
            trailingIcon = { TextButton(onClick = vm::search) { Text("Go") } },
        )
        Row(Modifier.horizontalScroll(rememberScrollState())) {
            KINDS.forEach { (value, label) ->
                FilterChip(
                    selected = state.kind == value,
                    onClick = { vm.setKind(value) },
                    label = { Text(label) },
                    modifier = Modifier.padding(end = 4.dp),
                )
            }
        }
        Row {
            TextButton(onClick = { vm.setArchived(!state.archived) }) {
                Text(if (state.archived) "Show active" else "Show archived")
            }
            TextButton(onClick = vm::requestClearAll) { Text("Clear all") }
        }
        state.status?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        state.error?.let { error ->
            Text(error, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = { vm.load(); vm.loadPreferences() }) { Text("Retry") }
        }
        if (state.isLoading) Text("Loading…")
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(state.items, key = { it.id }) { item ->
                MemoryCard(
                    item = item,
                    onEdit = { editing = item },
                    onArchive = { vm.archive(item.id) },
                    onDelete = { deleting = item },
                )
            }
        }
        if (!state.isLoading && state.items.isEmpty() && state.error == null) {
            Text(if (state.archived) "No archived memories." else "No memories yet.")
        }
    }

    editing?.let { memory ->
        EditMemoryDialog(
            memory = memory,
            onDismiss = { editing = null },
            onSave = { content, kind, importance ->
                vm.edit(memory.id, content, kind, importance)
                editing = null
            },
        )
    }
    deleting?.let { memory ->
        DeleteMemoryDialog(
            memory = memory,
            onDismiss = { deleting = null },
            onDelete = { permanent ->
                vm.delete(memory.id, permanent)
                deleting = null
            },
        )
    }
    if (state.confirmClearAll) {
        AlertDialog(
            onDismissRequest = vm::dismissClearAll,
            title = { Text("Clear all memories?") },
            text = {
                Text(
                    "Every memory is hidden from BLITZ immediately. " +
                        "This cannot be undone from the app."
                )
            },
            confirmButton = {
                TextButton(onClick = vm::clearAll) { Text("Clear all") }
            },
            dismissButton = {
                TextButton(onClick = vm::dismissClearAll) { Text("Cancel") }
            },
        )
    }
}

@Composable
private fun MemoryCard(
    item: Memory,
    onEdit: () -> Unit,
    onArchive: () -> Unit,
    onDelete: () -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp)) {
            Text(item.content, style = MaterialTheme.typography.titleMedium)
            Text(
                "${kindLabel(item.kind)} · ${originLabel(item)}",
                style = MaterialTheme.typography.bodySmall,
            )
            if (item.origin == "inferred" && item.confidence != null) {
                Text(
                    "Confidence ${(item.confidence * 100).roundToInt()}%",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            Row {
                TextButton(onClick = onEdit) { Text("Edit") }
                if (item.archivedAt == null) {
                    TextButton(onClick = onArchive) { Text("Archive") }
                }
                TextButton(onClick = onDelete) { Text("Delete") }
            }
        }
    }
}

@Composable
private fun EditMemoryDialog(
    memory: Memory,
    onDismiss: () -> Unit,
    onSave: (String, String, Int?) -> Unit,
) {
    var content by remember(memory.id) { mutableStateOf(memory.content) }
    var kind by remember(memory.id) { mutableStateOf(memory.kind) }
    var importance by remember(memory.id) { mutableStateOf(memory.importance.toString()) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Edit memory") },
        text = {
            Column {
                OutlinedTextField(
                    value = content,
                    onValueChange = { content = it },
                    label = { Text("Memory") },
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = importance,
                    onValueChange = { value -> importance = value.filter(Char::isDigit).take(1) },
                    label = { Text("Importance 1-5") },
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(Modifier.horizontalScroll(rememberScrollState())) {
                    KINDS.filter { it.first != null }.forEach { (value, label) ->
                        FilterChip(
                            selected = kind == value,
                            onClick = { kind = value!! },
                            label = { Text(label) },
                            modifier = Modifier.padding(end = 4.dp),
                        )
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = content.isNotBlank(),
                onClick = { onSave(content, kind, importance.toIntOrNull()) },
            ) { Text("Save") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun DeleteMemoryDialog(
    memory: Memory,
    onDismiss: () -> Unit,
    onDelete: (Boolean) -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Delete this memory?") },
        text = {
            Text(
                "\"${memory.content.take(120)}\"\n\n" +
                    "Delete hides it from BLITZ immediately and purges it after retention. " +
                    "Delete permanently removes it now."
            )
        },
        confirmButton = {
            Row {
                TextButton(onClick = { onDelete(false) }) { Text("Delete") }
                TextButton(onClick = { onDelete(true) }) { Text("Delete permanently") }
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

private fun kindLabel(kind: String): String =
    kind.replaceFirstChar { it.uppercase() }

private fun originLabel(memory: Memory): String = when (memory.origin) {
    "inferred" -> "Inferred"
    "user_corrected" -> "Corrected"
    else -> "Explicit"
}
