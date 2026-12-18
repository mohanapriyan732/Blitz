package com.blitz.app.conversation

import org.junit.Assert.assertEquals
import org.junit.Test

class SseParserTest {
    private val json = "\"{\\\"text\\\":\\\"hello\\\"}\""

    @Test
    fun `parses single complete event`() {
        val events = SseParser().feed("event: delta\ndata: {\"text\":\"hi\"}\n\n")
        assertEquals(1, events.size)
        assertEquals("delta", events[0].name)
        assertEquals("{\"text\":\"hi\"}", events[0].data)
    }

    @Test
    fun `handles fragmented events across chunks`() {
        val parser = SseParser()
        assertEquals(0, parser.feed("event: del").size)
        assertEquals(0, parser.feed("ta\ndata: {\"text\":").size)
        val events = parser.feed("\"hello\"}\n\n")
        assertEquals(1, events.size)
        assertEquals("delta", events[0].name)
        assertEquals("{\"text\":\"hello\"}", events[0].data)
    }

    @Test
    fun `handles CRLF boundaries`() {
        val events = SseParser().feed("event: done\r\ndata: {}\r\n\r\n")
        assertEquals(1, events.size)
        assertEquals("done", events[0].name)
        assertEquals("{}", events[0].data)
    }

    @Test
    fun `flush emits trailing event without blank line`() {
        val parser = SseParser()
        assertEquals(0, parser.feed("event: error\ndata: {\"code\":\"X\"}").size)
        val flushed = parser.flush()
        assertEquals(1, flushed.size)
        assertEquals("error", flushed[0].name)
    }

    @Test
    fun `ignores comments and keeps multi-line data`() {
        val events = SseParser().feed(": ping\nevent: start\ndata: one\ndata: two\n\n")
        assertEquals(1, events.size)
        assertEquals("one\ntwo", events[0].data)
    }

    @Test
    fun `multiple events in one chunk`() {
        val events = SseParser().feed("event: start\ndata: {}\n\nevent: delta\ndata: {\"text\":\"a\"}\n\n")
        assertEquals(listOf("start", "delta"), events.map { it.name })
    }
}
