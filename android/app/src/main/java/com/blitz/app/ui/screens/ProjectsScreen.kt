package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import com.blitz.app.data.model.Project
import com.blitz.app.data.model.ProjectTask
import com.blitz.app.projects.ProjectsViewModel

@Composable
fun ProjectsScreen(container: AppContainer) {
    val vm: ProjectsViewModel = viewModel { ProjectsViewModel(container.projects) }
    val state by vm.state.collectAsState()

    LaunchedEffect(Unit) { vm.load() }

    Column(
        modifier = Modifier.fillMaxWidth().padding(12.dp).verticalScroll(rememberScrollState())
    ) {
        Text("Projects", style = MaterialTheme.typography.headlineMedium)
        state.error?.let { error ->
            Text(error, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = vm::load) { Text("Retry") }
        }
        state.status?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        if (state.isLoading) Text("Working…")

        val selected = state.selected
        if (selected == null) {
            ProjectList(state.projects, onOpen = vm::open)
            Text("New project", style = MaterialTheme.typography.titleMedium)
            OutlinedTextField(
                value = state.title,
                onValueChange = vm::setTitle,
                label = { Text("Title") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = state.goal,
                onValueChange = vm::setGoal,
                label = { Text("Goal") },
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = state.criteria,
                onValueChange = vm::setCriteria,
                label = { Text("Completion criteria") },
                modifier = Modifier.fillMaxWidth(),
            )
            Button(onClick = vm::create) { Text("Create project") }
        } else {
            ProjectDetail(selected, vm)
        }
    }

    if (state.confirmCancel) {
        AlertDialog(
            onDismissRequest = vm::dismissCancel,
            title = { Text("Cancel this project?") },
            text = { Text("Open tasks are cancelled. History is retained and the project cannot be resumed.") },
            confirmButton = {
                TextButton(onClick = vm::cancel) { Text("Cancel project") }
            },
            dismissButton = {
                TextButton(onClick = vm::dismissCancel) { Text("Keep it") }
            },
        )
    }
}

@Composable
private fun ProjectList(projects: List<Project>, onOpen: (String) -> Unit) {
    if (projects.isEmpty()) {
        Text("No projects yet.")
        return
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        projects.forEach { project ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Text(project.title, style = MaterialTheme.typography.titleMedium)
                    Text(project.goal, style = MaterialTheme.typography.bodySmall)
                    Text("${project.status} · ${project.summary.progressPercent}% · " +
                        "${project.summary.completedTasks}/${project.summary.totalTasks} tasks")
                    TextButton(onClick = { onOpen(project.id) }) { Text("Open") }
                }
            }
        }
    }
}

@Composable
private fun ProjectDetail(project: Project, vm: ProjectsViewModel) {
    val state by vm.state.collectAsState()
    TextButton(onClick = vm::close) { Text("All projects") }
    Text(project.title, style = MaterialTheme.typography.headlineSmall)
    Text(project.goal)
    Text("Status: ${project.status} · ${project.summary.progressPercent}% complete")
    if (project.completionCriteria.isNotBlank()) {
        Text("Done when: ${project.completionCriteria}", style = MaterialTheme.typography.bodySmall)
    }
    project.verificationNote?.let { Text("Verified: $it", style = MaterialTheme.typography.bodySmall) }

    Row {
        if (project.status == "active") {
            TextButton(onClick = vm::pause) { Text("Pause") }
        } else if (project.status == "paused") {
            TextButton(onClick = vm::resume) { Text("Resume") }
        }
        if (project.status in setOf("active", "paused")) {
            TextButton(onClick = vm::requestCancel) { Text("Cancel") }
            TextButton(onClick = vm::verify) { Text("Verify complete") }
        }
    }

    if (project.milestones.isNotEmpty()) {
        Text("Milestones", style = MaterialTheme.typography.titleMedium)
        project.milestones.forEach { milestone ->
            Text("${milestone.sequence}. ${milestone.title} · ${milestone.status}")
        }
    }

    Text("Tasks", style = MaterialTheme.typography.titleMedium)
    if (project.tasks.isEmpty()) Text("No tasks yet.")
    project.tasks.forEach { task -> TaskRow(task, vm) }

    OutlinedTextField(
        value = state.taskTitle,
        onValueChange = vm::setTaskTitle,
        label = { Text("New task") },
        singleLine = true,
        modifier = Modifier.fillMaxWidth(),
    )
    Row {
        FilterChip(
            selected = state.taskKind == "manual",
            onClick = { vm.setTaskKind("manual") },
            label = { Text("Manual") },
            modifier = Modifier.padding(end = 4.dp),
        )
        FilterChip(
            selected = state.taskKind == "agent",
            onClick = { vm.setTaskKind("agent") },
            label = { Text("Agent") },
        )
    }
    Button(onClick = vm::addTask) { Text("Add task") }

    OutlinedTextField(
        value = state.note,
        onValueChange = vm::setNote,
        label = { Text("Note / verification evidence") },
        modifier = Modifier.fillMaxWidth(),
    )
    TextButton(onClick = vm::addNote) { Text("Save note") }

    if (project.events.isNotEmpty()) {
        Text("History", style = MaterialTheme.typography.titleMedium)
        project.events.take(10).forEach { event ->
            Text("${event.kind} (${event.actor}): ${event.detail}", style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun TaskRow(task: ProjectTask, vm: ProjectsViewModel) {
    Card(modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
        Column(Modifier.padding(8.dp)) {
            Text(task.title, style = MaterialTheme.typography.bodyLarge)
            Text(
                "${task.kind} · ${task.status}" +
                    if (task.requiresApproval) " · approval" else "",
                style = MaterialTheme.typography.bodySmall,
            )
            task.lastError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            task.completionNote?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            Row {
                if (task.status == "waiting_approval") {
                    TextButton(onClick = { vm.approveTask(task.id) }) { Text("Approve") }
                }
                if (task.status !in setOf("completed", "cancelled")) {
                    TextButton(onClick = { vm.completeTask(task.id) }) { Text("Complete") }
                }
                if (task.status in setOf("failed", "blocked", "waiting_input")) {
                    TextButton(onClick = { vm.retryTask(task.id) }) { Text("Retry") }
                }
            }
        }
    }
}
