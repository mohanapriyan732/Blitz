package com.blitz.app.ui.neon

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.blitz.app.ui.theme.NeonCyan
import com.blitz.app.ui.theme.NeonPink

/**
 * Thin diagonal neon rain. Draw-phase state reads mean each frame only
 * invalidates drawing, not composition. It stops when the app is backgrounded.
 */
@Composable
fun RainBackground(
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    dropCount: Int = 44,
) {
    val field = remember(dropCount) { RainField(dropCount) }
    val lifecycleOwner = LocalLifecycleOwner.current
    var running by remember(enabled) { mutableStateOf(enabled) }

    DisposableEffect(lifecycleOwner, enabled) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> running = enabled
                Lifecycle.Event.ON_STOP -> running = false
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    var frame by remember { mutableLongStateOf(0L) }
    LaunchedEffect(running) {
        if (!running) return@LaunchedEffect
        var last = 0L
        while (true) {
            withFrameNanos { now ->
                val delta =
                    if (last == 0L) 0f else ((now - last) / 1_000_000_000f).coerceAtMost(0.05f)
                last = now
                field.advance(delta)
                frame = now
            }
        }
    }

    Canvas(modifier.fillMaxSize()) {
        if (!enabled) return@Canvas
        @Suppress("UNUSED_EXPRESSION")
        frame // draw-phase read: redraw without recomposition
        val stroke = 1.dp.toPx()
        field.drops.forEach { drop ->
            val color: Color = (if (drop.pink) NeonPink else NeonCyan).copy(alpha = drop.alpha)
            val startX = drop.x * size.width
            val startY = drop.y * size.height
            drawLine(
                color = color,
                start = Offset(startX, startY),
                end = Offset(
                    startX - drop.length * size.height * 0.18f,
                    startY - drop.length * size.height,
                ),
                strokeWidth = stroke,
            )
        }
    }
}
