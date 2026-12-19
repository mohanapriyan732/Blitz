package com.blitz.app.ui.theme

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Restrained neon effects shared by every screen. */
object Neon {
    const val GLOW_BLUR = 14f
    const val SUBTLE_BLUR = 8f
}

val TerminalTextStyle = TextStyle(
    fontFamily = FontFamily.Monospace,
    fontSize = 12.sp,
    lineHeight = 16.sp,
    letterSpacing = 0.2.sp,
)

val TerminalSmallStyle = TerminalTextStyle.copy(fontSize = 10.sp, lineHeight = 13.sp)

/** Text bloom without drawing extra layers. */
fun TextStyle.neonGlow(color: Color, blur: Float = Neon.GLOW_BLUR): TextStyle =
    copy(shadow = Shadow(color = color.copy(alpha = 0.85f), blurRadius = blur))

fun Modifier.neonBorder(
    color: Color = BorderBlueGrey,
    width: Dp = 1.dp,
    corner: Dp = 10.dp,
): Modifier = border(width, color, RoundedCornerShape(corner))

fun Modifier.panel(
    color: Color = CarbonSurface,
    corner: Dp = 10.dp,
): Modifier = background(color, RoundedCornerShape(corner))

val NeonLabelStyle = TerminalSmallStyle.copy(
    fontWeight = FontWeight.Medium,
    letterSpacing = 1.4.sp,
)
