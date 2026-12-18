package com.blitz.app.data.model

import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ApiSerializationTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun `error envelope uses snake_case fields`() {
        val payload = """{"error":{"code":"NOT_FOUND","message":"Conversation not found","details":null}}"""
        val parsed = json.decodeFromString<ApiErrorResponse>(payload)
        assertEquals("NOT_FOUND", parsed.error.code)
        assertEquals("Conversation not found", parsed.error.message)
    }

    @Test
    fun `page of workflows parses`() {
        val payload = """{"items":[{"id":"w1","title":"Plan","status":"running","steps":[]}],"limit":50,"offset":0,"has_more":false}"""
        val page = json.decodeFromString<Page<Workflow>>(payload)
        assertEquals(1, page.items.size)
        assertEquals("running", page.items[0].status)
        assertEquals(false, page.hasMore)
    }

    @Test
    fun `device ack serializes error category correctly`() {
        val ack = DeviceAck(errorCategory = "UNSUPPORTED_TOOL")
        val encoded = json.encodeToString(ack)
        assertTrue(encoded.contains("error_category"))
        assertTrue(!encoded.contains("errorCategory"))
    }

    @Test
    fun `chat response parses with usage fields`() {
        val payload = """
            {"user_message":{"id":"m1","conversation_id":"c1","role":"user","content":"hi","created_at":"2026-01-01T00:00:00Z"},
             "assistant_message":{"id":"m2","conversation_id":"c1","role":"assistant","content":"hello","created_at":"2026-01-01T00:00:01Z"},
             "provider":"gemini","model":"gemini-3.1-flash-lite","intent":"QUESTION",
             "usage":{"input_tokens":10,"output_tokens":5},"replayed":false}
        """.trimIndent()
        val response = json.decodeFromString<ChatResponse>(payload)
        assertEquals("gemini", response.provider)
        assertEquals(10, response.usage.inputTokens)
        assertEquals("m2", response.assistantMessage.id)
    }

    @Test
    fun `unknown fields are ignored for forward compatibility`() {
        val payload = """{"error":{"code":"X","message":"y","details":null,"future":1},"extra":true}"""
        val parsed = json.decodeFromString<ApiErrorResponse>(payload)
        assertEquals("X", parsed.error.code)
    }
}
