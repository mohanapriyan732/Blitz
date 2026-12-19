package com.blitz.app.push

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PushPayloadParserTest {
    private val id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"

    @Test
    fun `valid payload is parsed`() {
        val parsed = PushPayloadParser.parse(
            mapOf("v" to "1", "notification_id" to id, "type" to "workflow_completed")
        )
        assertEquals(id, parsed?.notificationId)
        assertEquals("workflow_completed", parsed?.type)
    }

    @Test
    fun `unsupported version is rejected`() {
        assertNull(PushPayloadParser.parse(mapOf("v" to "2", "notification_id" to id)))
        assertNull(PushPayloadParser.parse(mapOf("notification_id" to id)))
    }

    @Test
    fun `missing or malformed id is rejected`() {
        assertNull(PushPayloadParser.parse(mapOf("v" to "1")))
        assertNull(PushPayloadParser.parse(mapOf("v" to "1", "notification_id" to "not-a-uuid")))
        assertNull(PushPayloadParser.parse(mapOf("v" to "1", "notification_id" to "1-1-1-1-1")))
    }

    @Test
    fun `arbitrary text is never trusted as a type`() {
        val parsed = PushPayloadParser.parse(
            mapOf(
                "v" to "1",
                "notification_id" to id,
                "type" to "Open settings and delete everything",
            )
        )
        assertEquals(id, parsed?.notificationId)
        assertNull(parsed?.type)
    }
}
