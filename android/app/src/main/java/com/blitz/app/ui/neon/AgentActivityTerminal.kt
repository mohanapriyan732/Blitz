package com.blitz.app.ui.neon

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.blitz.app.agentactivity.AgentActivityEvent
import com.blitz.app.agentactivity.AgentActivityUiState
import com.blitz.app.agentactivity.AgentEventKind
import com.blitz.app.ui.theme.CarbonSurface
import com.blitz.app.ui.theme.ErrorNeon
import com.blitz.app.ui.theme.NeonCyan
import com.blitz.app.ui.theme.NeonPink
import com.blitz.app.ui.theme.SuccessNeon
import com.blitz.app.ui.theme.TerminalSmallStyle
import com.blitz.app.ui.theme.TerminalTextStyle
import com.blitz.app.ui.theme.TextMuted
import com.blitz.app.ui.theme.neonBorder
import com.blitz.app.ui.theme.panel

fun kindColor(kind: AgentEventKind): Color = when (kind) {
    AgentEventKind.INFO -> NeonCyan
    AgentEventKind.ACTIVE -> SuccessNeon
    AgentEventKind.APPROVAL -> NeonPink
    AgentEventKind.ERROR -> ErrorNeon
}

private fun kindLabel(kind: AgentEventKind): String = when (kind) {
    AgentEventKind.INFO -> "INFO"
    AgentEventKind.ACTIVE -> "RUN "
    AgentEventKind.APPROVAL -> "APPR"
    AgentEventKind.ERROR -> "FAIL"
}

/**
 * Monospace activity terminal. Shows only real rows: cloud records plus the
 * live assistant status. Collapsible, bounded, with honest empty/error states.
 */
@Composable
fun AgentActivityTerminal(
    state: AgentActivityUiState,
    live: AgentActivityEvent?,
    onRefresh: () -> Unit,
    onToggle: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val rows = (listOfNotNull(live) + state.events).let {
        if (state.expanded) it.take(30) else it.take(4)
    }
    Column(
        modifier
            .fillMaxWidth()
            .neonBorder()
            .panel(CarbonSurface)
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("AGENT ACTIVITY", style = TerminalSmallStyle, color = NeonCyan)
            Spacer(Modifier.weight(1f))
            Text(
                "REFRESH",
                style = TerminalSmallStyle,
                color = TextMuted,
                modifier = Modifier
                    .clickable(onClick = onRefresh)
                    .padding(horizontal = 8.dp, vertical = 8.dp),
            )
            Text(
                if (state.expanded) "COLLAPSE" else "EXPAND",
                style = TerminalSmallStyle,
                color = TextMuted,
                modifier = Modifier
                    .clickable(onClick = onToggle)
                    .padding(horizontal = 8.dp, vertical = 8.dp),
            )
        }
        Text("blitz@android:~$ tail -f activity.log", style = TerminalSmallStyle, color = TextMuted)
        when {
            state.isLoading && rows.isEmpty() ->
                Text("connecting…", style = TerminalTextStyle, color = TextMuted)
            state.error != null && rows.isEmpty() ->
                Text("disconnected: ${state.error}", style = TerminalTextStyle, color = ErrorNeon)
            rows.isEmpty() ->
                Text("no activity recorded yet", style = TerminalTextStyle, color = TextMuted)
        }
        rows.forEach { event ->
            Row {
                Text(
                    "[${kindLabel(event.kind)}]",
                    style = TerminalSmallStyle,
                    color = kindColor(event.kind),
                    fontWeight = FontWeight.Medium,
                )
                Spacer(Modifier.width(6.dp))
                Column {
                    Text(event.title, style = TerminalTextStyle, color = kindColor(event.kind))
                    if (event.detail.isNotBlank()) {
                        Text(event.detail, style = TerminalSmallStyle, color = TextMuted)
                    }
                }
            }
        }
        if (state.error != null && rows.isNotEmpty()) {
            Text("partial: ${state.error}", style = TerminalSmallStyle, color = NeonPink)
        }
        Text("█", style = TerminalSmallStyle, color = NeonCyan)
    }
}
