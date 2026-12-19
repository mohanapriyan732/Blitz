package com.blitz.app.ui.theme

import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.ui.graphics.Color

// Neon Rain / Cyberpunk Command Centre palette.
val VoidBlack = Color(0xFF030305)
val CarbonSurface = Color(0xFF0A0C12)
val GraphitePanel = Color(0xFF12161F)
val BorderBlueGrey = Color(0xFF1B2333)

val NeonCyan = Color(0xFF20E6FF)
val NeonPink = Color(0xFFFF3D9A)
val TextPrimary = Color(0xFFE6EDF5)
val TextMuted = Color(0xFF8A93A6)
val ErrorNeon = Color(0xFFFF5C7A)
val SuccessNeon = Color(0xFF3DFFB5)

// Legacy aliases kept for existing references.
val Graphite900 = VoidBlack
val Graphite800 = CarbonSurface
val Graphite700 = GraphitePanel
val MidnightNavy = Color(0xFF08101C)
val Cobalt500 = NeonCyan
val Cobalt400 = NeonCyan
val Cyan300 = NeonCyan
val TextSecondary = TextMuted
val ErrorRed = ErrorNeon
val SuccessGreen = SuccessNeon

val DarkColors = darkColorScheme(
    primary = NeonCyan,
    onPrimary = VoidBlack,
    primaryContainer = Color(0xFF062A33),
    onPrimaryContainer = NeonCyan,
    secondary = NeonPink,
    onSecondary = VoidBlack,
    secondaryContainer = Color(0xFF34101F),
    onSecondaryContainer = NeonPink,
    tertiary = SuccessNeon,
    onTertiary = VoidBlack,
    background = VoidBlack,
    onBackground = TextPrimary,
    surface = CarbonSurface,
    onSurface = TextPrimary,
    surfaceVariant = GraphitePanel,
    onSurfaceVariant = TextMuted,
    surfaceContainer = GraphitePanel,
    surfaceContainerHigh = Color(0xFF161B26),
    surfaceContainerHighest = Color(0xFF1B2130),
    outline = BorderBlueGrey,
    outlineVariant = Color(0xFF141A26),
    error = ErrorNeon,
    onError = VoidBlack,
)

val LightColors = lightColorScheme(
    primary = Color(0xFF007D8F),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFD3F7FC),
    onPrimaryContainer = Color(0xFF00363D),
    secondary = Color(0xFFB0175C),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFFFD9E5),
    onSecondaryContainer = Color(0xFF3F0018),
    background = Color(0xFFF3F5FA),
    onBackground = Color(0xFF0B1017),
    surface = Color.White,
    onSurface = Color(0xFF0B1017),
    surfaceVariant = Color(0xFFE7EBF2),
    onSurfaceVariant = Color(0xFF4A5464),
    outline = Color(0xFFC3CAD6),
    outlineVariant = Color(0xFFDDE2EA),
    error = Color(0xFFB3261E),
    onError = Color.White,
)
