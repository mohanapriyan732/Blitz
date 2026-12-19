package com.blitz.app.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SpeechChunkerTest {
    @Test
    fun `emits complete sentences as soon as they are long enough`() {
        val chunker = SpeechChunker(minChunkChars = 10, maxChunkChars = 80)
        assertEquals(
            listOf("This is a sentence."),
            chunker.append("This is a sentence. And a short"),
        )
        assertEquals(listOf("And a short one!"), chunker.append(" one!"))
        assertNull(chunker.flush())
    }

    @Test
    fun `holds short fragments until the stream ends`() {
        val chunker = SpeechChunker(minChunkChars = 24)
        assertEquals(emptyList<String>(), chunker.append("Hi there. "))
        assertEquals("Hi there.", chunker.flush())
    }

    @Test
    fun `newline always flushes a line`() {
        val chunker = SpeechChunker(minChunkChars = 100)
        assertEquals(listOf("Short line"), chunker.append("Short line\nnext"))
    }

    @Test
    fun `oversized text is split at whitespace`() {
        val chunker = SpeechChunker(minChunkChars = 10, maxChunkChars = 20)
        val chunks = chunker.append("word ".repeat(12))
        assertTrueAllChunksBounded(chunks, 20)
        val rest = chunker.flush()
        if (rest != null) {
            org.junit.Assert.assertTrue("rest too long: ${rest.length}", rest.length <= 20)
        }
    }

    private fun assertTrueAllChunksBounded(chunks: List<String>, max: Int) {
        org.junit.Assert.assertTrue(chunks.isNotEmpty())
        chunks.forEach {
            org.junit.Assert.assertTrue("chunk too long: ${it.length}", it.length <= max)
        }
    }

    @Test
    fun `flush clears the buffer`() {
        val chunker = SpeechChunker()
        chunker.append("pending text")
        assertEquals("pending text", chunker.flush())
        assertNull(chunker.flush())
    }
}
