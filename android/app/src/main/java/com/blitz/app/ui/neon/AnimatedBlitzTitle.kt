package com.blitz.app.ui.neon

import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.sp
import com.blitz.app.ui.theme.NeonCyan
import com.blitz.app.ui.theme.NeonPink
import kotlinx.coroutines.delay

/** Static two-tone neon wordmark. */
@Composable
fun BlitzWordmark(
    modifier: Modifier = Modifier,
    fontSize: TextUnit = 34.sp,
) {
    Row(modifier) {
        "BLITZ".forEachIndexed { index, letter ->
            val color = if (index % 2 == 0) NeonCyan else NeonPink
            Text(
                text = letter.toString(),
                color = color,
                fontSize = fontSize,
                fontWeight = FontWeight.Bold,
                letterSpacing = 2.sp,
                style = TextStyle(
                    shadow = Shadow(color = color.copy(alpha = 0.8f), blurRadius = 14f)
                ),
            )
        }
    }
}

/**
 * Short (about 2 seconds) skippable startup sequence: rain -> reveal -> flicker
 * -> stabilized glow. Flicker is slow and partial (no full-screen flashing).
 */
@Composable
fun AnimatedBlitzTitle(
    modifier: Modifier = Modifier,
    animationsEnabled: Boolean,
    onFinished: () -> Unit,
) {
    var revealed by remember { mutableIntStateOf(0) }
    var flickerFrame by remember { mutableIntStateOf(-1) }
    var stabilized by remember { mutableStateOf(false) }
    var finished by remember { mutableStateOf(false) }

    fun finish() {
        if (!finished) {
            finished = true
            onFinished()
        }
    }

    LaunchedEffect(animationsEnabled) {
        if (!animationsEnabled) {
            finish()
            return@LaunchedEffect
        }
        delay(300)
        for (index in 1..5) {
            revealed = index
            delay(110)
        }
        repeat(5) { frame ->
            flickerFrame = frame
            delay(120)
        }
        flickerFrame = -1
        stabilized = true
        delay(450)
        flickerFrame = 99 // one subtle post-stabilization flicker
        delay(90)
        flickerFrame = -1
        delay(180)
        finish()
    }

    Row(
        modifier.clickable(
            interactionSource = remember { MutableInteractionSource() },
            indication = null,
        ) { finish() }
    ) {
        "BLITZ".forEachIndexed { index, letter ->
            val visible = index < revealed
            val flickering =
                flickerFrame >= 0 && index < revealed && ((flickerFrame + index * 3) % 6 == 0)
            val color = if (index % 2 == 0) NeonCyan else NeonPink
            Text(
                text = letter.toString(),
                modifier = Modifier.alpha(
                    when {
                        !visible -> 0.08f
                        flickering -> 0.35f
                        else -> 1f
                    }
                ),
                color = color,
                fontSize = 46.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 3.sp,
                style = TextStyle(
                    shadow = Shadow(
                        color = color.copy(alpha = if (stabilized) 0.9f else 0.5f),
                        blurRadius = if (stabilized) 18f else 10f,
                    )
                ),
            )
        }
    }
}
