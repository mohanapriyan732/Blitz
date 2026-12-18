package com.blitz.app.ui.theme

import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.ui.graphics.Color

val Graphite900 = Color(0xFF0B1017)
val Graphite800 = Color(0xFF111925)
val Graphite700 = Color(0xFF182233)
val MidnightNavy = Color(0xFF0C1628)
val Cobalt500 = Color(0xFF2F6BFF)
val Cobalt400 = Color(0xFF5B8CFF)
val Cyan300 = Color(0xFF49D5E8)
val TextPrimary = Color(0xFFEAF0FA)
val TextSecondary = Color(0xFF9AA9BE)
val ErrorRed = Color(0xFFFF6B6B)
val SuccessGreen = Color(0xFF54D6A0)

val DarkColors = darkColorScheme(
    primary = Cobalt400,
    onPrimary = Color.White,
    primaryContainer = Color(0xFF1B3E8A),
    secondary = Cyan300,
    background = Graphite900,
    surface = Graphite800,
    surfaceVariant = Graphite700,
    onBackground = TextPrimary,
    onSurface = TextPrimary,
    error = ErrorRed,
)

val LightColors = lightColorScheme(
    primary = Cobalt500,
    onPrimary = Color.White,
    secondary = Color(0xFF00879B),
    background = Color(0xFFF5F7FB),
    surface = Color.White,
    onBackground = Color(0xFF101726),
    onSurface = Color(0xFF101726),
)
