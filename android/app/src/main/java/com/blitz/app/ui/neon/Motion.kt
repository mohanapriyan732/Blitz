package com.blitz.app.ui.neon

import android.provider.Settings
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import kotlin.random.Random

/**
 * Reduced-motion policy: decorative animation runs only when the user setting
 * is on AND Android's animator scale is not disabled.
 */
fun animationsEnabled(userSetting: Boolean, systemAnimationsEnabled: Boolean): Boolean =
    userSetting && systemAnimationsEnabled

@Composable
fun rememberSystemAnimationsEnabled(): Boolean {
    val context = LocalContext.current
    return remember(context) {
        Settings.Global.getFloat(
            context.contentResolver,
            Settings.Global.ANIMATOR_DURATION_SCALE,
            1f,
        ) > 0f
    }
}

/** Normalized diagonal rain streak. Mutable by design: updated in the draw loop. */
class RainDrop(
    val x: Float,
    var y: Float,
    val speed: Float,
    val length: Float,
    val alpha: Float,
    val pink: Boolean,
)

/**
 * Deterministic rain field in normalized coordinates. No Android dependencies,
 * so the motion is unit-testable and cheap (a few dozen lines per frame).
 */
class RainField(count: Int = 44, seed: Long = 11L) {
    val drops: List<RainDrop>

    init {
        val random = Random(seed)
        drops = List(count) {
            RainDrop(
                x = random.nextFloat(),
                y = random.nextFloat() * 1.6f - 0.6f,
                speed = 0.12f + random.nextFloat() * 0.35f,
                length = 0.04f + random.nextFloat() * 0.10f,
                alpha = 0.06f + random.nextFloat() * 0.18f,
                pink = random.nextFloat() < 0.22f,
            )
        }
    }

    fun advance(deltaSeconds: Float) {
        if (deltaSeconds <= 0f) return
        drops.forEach { drop ->
            drop.y += drop.speed * deltaSeconds
            while (drop.y - drop.length > 1f) {
                // Loop deterministically; keeps density constant for any delta.
                drop.y -= 1f + drop.length
            }
        }
    }
}
