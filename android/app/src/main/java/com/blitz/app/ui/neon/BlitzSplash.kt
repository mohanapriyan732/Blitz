package com.blitz.app.ui.neon

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.blitz.app.ui.theme.NeonLabelStyle
import com.blitz.app.ui.theme.TextMuted
import com.blitz.app.ui.theme.VoidBlack

/** Short, skippable startup identity screen. Tapping anywhere skips. */
@Composable
fun BlitzSplash(
    modifier: Modifier = Modifier,
    animationsEnabled: Boolean,
    onFinished: () -> Unit,
) {
    Box(
        modifier
            .fillMaxSize()
            .background(VoidBlack)
            .clickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null,
            ) { onFinished() }
    ) {
        RainBackground(Modifier.fillMaxSize(), enabled = animationsEnabled)
        Column(
            modifier = Modifier.align(Alignment.Center),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(18.dp),
        ) {
            AnimatedBlitzTitle(
                animationsEnabled = animationsEnabled,
                onFinished = onFinished,
            )
            Text(
                text = "PERSONAL AI COMMAND CENTRE",
                style = NeonLabelStyle,
                color = TextMuted,
            )
        }
        Text(
            text = "TAP TO SKIP",
            modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 32.dp),
            style = NeonLabelStyle,
            color = TextMuted,
        )
    }
}
