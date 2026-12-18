package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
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
import com.blitz.app.notifications.NotificationViewModel

@Composable
fun NotificationsScreen(container: AppContainer) {
    val vm: NotificationViewModel = viewModel { NotificationViewModel(container) }
    val state by vm.state.collectAsState()
    LaunchedEffect(Unit) { vm.refresh() }

    Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
        Text("Notifications", style = MaterialTheme.typography.headlineMedium)
        Row {
            TextButton(onClick = { vm.refresh() }) { Text("Refresh") }
            TextButton(onClick = { vm.markAllRead() }) { Text("Mark all read") }
        }
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(state.items, key = { it.id }) { notification ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(notification.title, style = MaterialTheme.typography.titleMedium)
                        Text(notification.body)
                        Text(notification.type)
                        if (notification.readAt == null) {
                            TextButton(onClick = { vm.markRead(notification.id) }) { Text("Mark read") }
                        }
                    }
                }
            }
        }
        if (state.items.isEmpty() && !state.isLoading) Text("No notifications.")
    }
}

@Composable
private fun Row(content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit) {
    androidx.compose.foundation.layout.Row(content = content)
}
