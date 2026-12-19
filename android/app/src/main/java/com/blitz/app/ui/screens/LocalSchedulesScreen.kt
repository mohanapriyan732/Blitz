package com.blitz.app.ui.screens

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.data.local.LocalScheduleEntity
import com.blitz.app.local.LocalSchedulesViewModel
import com.blitz.app.local.describeRecurrence
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
fun LocalSchedulesScreen(container: AppContainer) {
    val vm: LocalSchedulesViewModel = viewModel { LocalSchedulesViewModel(container) }
    val context = LocalContext.current
    val state by vm.state.collectAsState()
    val lifecycleOwner = LocalLifecycleOwner.current

    LaunchedEffect(Unit) { vm.load() }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) vm.onResume()
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    val recurring = state.items.filter { it.isRecurring && it.status in setOf("scheduled", "paused") }
    val oneTime = state.items.filter { !it.isRecurring && it.status in setOf("scheduled", "paused") }
    val attention = state.items.filter { it.status in setOf("missed", "failed") }

    Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
        Text("Local schedules", style = MaterialTheme.typography.headlineMedium)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            TextButton(onClick = {
                runCatching {
                    context.startActivity(
                        Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM)
                            .setData(Uri.parse("package:${context.packageName}"))
                            .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    )
                }
            }) { Text("Grant exact alarms") }
        }
        Row {
            TextButton(onClick = { vm.load() }) { Text("Refresh") }
            TextButton(onClick = { vm.resync() }) { Text("Re-arm") }
        }
        state.status?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (recurring.isNotEmpty()) {
                item { SectionTitle("Repeating") }
                items(recurring, key = { it.id }) { item ->
                    ScheduleCard(item, vm)
                }
            }
            if (oneTime.isNotEmpty()) {
                item { SectionTitle("Upcoming") }
                items(oneTime, key = { it.id }) { item ->
                    ScheduleCard(item, vm)
                }
            }
            if (attention.isNotEmpty()) {
                item { SectionTitle("Needs attention") }
                items(attention, key = { it.id }) { item ->
                    ScheduleCard(item, vm)
                }
            }
        }
        if (state.items.isEmpty()) Text("No local alarms, timers or reminders.")
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(text, style = MaterialTheme.typography.titleMedium)
}

@Composable
private fun ScheduleCard(item: LocalScheduleEntity, vm: LocalSchedulesViewModel) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp)) {
            Text(item.label, style = MaterialTheme.typography.titleMedium)
            Text("${item.type} · ${statusLabel(item.status)}")
            Text(format(item.targetEpochMillis, item.timezoneId))
            describeRecurrence(item)?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            if (item.status == "scheduled" || item.status == "paused") {
                if (!item.exactScheduled) Text("Approximate timing")
            }
            item.lastOutcome?.let {
                Text("Last occurrence: ${outcomeLabel(it)}", style = MaterialTheme.typography.bodySmall)
            }
            if (item.missedCount > 0) {
                Text("${item.missedCount} missed", style = MaterialTheme.typography.bodySmall)
            }
            Row {
                if (item.status == "paused") {
                    TextButton(onClick = { vm.resume(item.id) }) { Text("Resume") }
                } else if (item.status == "scheduled") {
                    TextButton(onClick = { vm.pause(item.id) }) { Text("Pause") }
                    TextButton(onClick = { vm.postpone(item.id) }) { Text("Postpone 1h") }
                } else if (item.status == "failed") {
                    TextButton(onClick = { vm.retry(item.id) }) { Text("Retry") }
                }
                if (item.status in setOf("scheduled", "paused")) {
                    TextButton(onClick = { vm.cancel(item.id) }) { Text("Cancel") }
                }
            }
        }
    }
}

private fun format(epochMillis: Long, zoneId: String): String =
    Instant.ofEpochMilli(epochMillis)
        .atZone(ZoneId.of(zoneId))
        .format(DateTimeFormatter.ofPattern("EEE d MMM HH:mm"))

/** Persisted statuses describe what is known, not what the user saw. */
private fun statusLabel(status: String): String = when (status) {
    "delivered" -> "Notification posted"
    "missed" -> "Missed"
    "failed" -> "Failed"
    "paused" -> "Paused"
    "cancelled" -> "Cancelled"
    else -> status.replaceFirstChar { it.uppercase() }
}

private fun outcomeLabel(outcome: String): String = when (outcome) {
    "posted" -> "notification posted"
    "blocked" -> "notification blocked"
    "missed" -> "missed"
    else -> outcome
}
