package com.blitz.app.devicecommands

import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CommandValidatorTest {
    @Test
    fun `unknown tool is rejected`() {
        assertFalse(CommandValidator.isSupported("shell.exec"))
        assertFalse(CommandValidator.isSupported("device.alarm.create"))
    }

    @Test
    fun `only notification tool is supported`() {
        assertTrue(CommandValidator.isSupported("device.notification.show"))
    }

    @Test
    fun `expired command is rejected`() {
        assertFalse(CommandValidator.isFresh("2020-01-01T00:00:00Z", nowMillis = 1_700_000_000_000L))
        assertTrue(CommandValidator.isFresh("2035-01-01T00:00:00Z", nowMillis = 1_700_000_000_000L))
    }

    @Test
    fun `payload title must be a string`() {
        val valid = mapOf("title" to JsonPrimitive("Hydrate"))
        val invalid = mapOf("title" to JsonPrimitive(42))
        assertTrue(CommandValidator.titleOf(valid).isNotBlank())
        assertFalse(CommandValidator.titleOf(invalid).isNotBlank())
    }
}

