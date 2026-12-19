package com.blitz.app.ui.neon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MotionTest {
    @Test
    fun `animations require both the user setting and system animations`() {
        assertTrue(animationsEnabled(userSetting = true, systemAnimationsEnabled = true))
        assertEquals(false, animationsEnabled(true, false))
        assertEquals(false, animationsEnabled(false, true))
        assertEquals(false, animationsEnabled(false, false))
    }

    @Test
    fun `rain field is deterministic for a seed`() {
        val first = RainField(12, seed = 42L)
        val second = RainField(12, seed = 42L)
        assertEquals(first.drops.map { it.x }, second.drops.map { it.x })
        assertEquals(first.drops.map { it.speed }, second.drops.map { it.speed })
    }

    @Test
    fun `advance moves drops downward and wraps them`() {
        val field = RainField(4, seed = 7L)
        val before = field.drops.map { it.y }
        field.advance(0.1f)
        field.drops.forEachIndexed { index, drop ->
            assertTrue(drop.y > before[index])
        }
        // A long step wraps streaks back to the top without losing count.
        field.advance(10f)
        assertEquals(4, field.drops.size)
        assertTrue(field.drops.all { it.y <= 1.0f })
    }

    @Test
    fun `non positive delta does nothing`() {
        val field = RainField(3)
        val before = field.drops.map { it.y }
        field.advance(0f)
        field.advance(-1f)
        assertEquals(before, field.drops.map { it.y })
    }
}
