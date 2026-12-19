package com.blitz.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.blitz.app.AppContainer
import com.blitz.app.planning.PlanningViewModel

@Composable
fun PlannerScreen(container: AppContainer) {
    val vm: PlanningViewModel = viewModel { PlanningViewModel(container.planning) }
    val state by vm.state.collectAsState()

    Column(
        modifier = Modifier.fillMaxWidth().padding(12.dp).verticalScroll(rememberScrollState())
    ) {
        Text("Plan a task", style = MaterialTheme.typography.headlineMedium)
        Text(
            "BLITZ proposes a validated plan first. Nothing runs until you confirm.",
            style = MaterialTheme.typography.bodySmall,
        )
        OutlinedTextField(
            value = state.request,
            onValueChange = vm::setRequest,
            label = { Text("What should BLITZ do?") },
            modifier = Modifier.fillMaxWidth(),
        )
        Button(
            onClick = vm::preview,
            enabled = state.request.isNotBlank() && !state.isLoading,
        ) { Text("Preview plan") }

        state.status?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        state.error?.let { error ->
            Text(error, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = vm::preview) { Text("Retry") }
        }
        if (state.isLoading) Text("Working…")

        state.draft?.let { draft ->
            val plan = draft.plan
            Card(modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(plan.goal, style = MaterialTheme.typography.titleMedium)
                    if (plan.intent.isNotBlank()) Text("Intent: ${plan.intent}")
                    Text("Risk: ${plan.riskLevel.replaceFirstChar { it.uppercase() }}")
                    plan.constraints.forEach { Text("Constraint: $it") }
                    if (plan.explanation.isNotBlank()) Text(plan.explanation)
                    Text("Status: ${draft.status}", style = MaterialTheme.typography.bodySmall)

                    if (plan.needsClarification || draft.status == "needs_clarification") {
                        Text("BLITZ needs more information:")
                        draft.questions.forEachIndexed { index, question ->
                            Text(question)
                            OutlinedTextField(
                                value = state.answers.getOrElse(index) { "" },
                                onValueChange = { vm.setAnswer(index, it) },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                        Button(
                            onClick = vm::clarify,
                            enabled = !state.isLoading &&
                                state.answers.size == draft.questions.size &&
                                state.answers.all { it.isNotBlank() },
                        ) { Text("Submit answers") }
                    } else {
                        plan.steps.forEach { step ->
                            Text(
                                "${step.sequence}. ${step.toolId}" +
                                    if (step.requiresApproval) " · approval required" else "",
                                style = MaterialTheme.typography.bodyMedium,
                            )
                            if (step.dependsOn.isNotEmpty()) {
                                Text(
                                    "   after step ${step.dependsOn.joinToString(", ")}",
                                    style = MaterialTheme.typography.bodySmall,
                                )
                            }
                            if (step.reason.isNotBlank()) {
                                Text("   ${step.reason}", style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        if (plan.approvalSteps.isNotEmpty()) {
                            Text(
                                "Approval needed for step(s): " +
                                    plan.approvalSteps.joinToString(", "),
                                color = MaterialTheme.colorScheme.error,
                            )
                        }
                        Row {
                            Button(
                                onClick = vm::execute,
                                enabled = !state.isLoading && draft.status == "ready",
                            ) { Text("Run plan") }
                            TextButton(onClick = vm::discard) { Text("Discard") }
                        }
                    }
                }
            }
        }
    }
}
