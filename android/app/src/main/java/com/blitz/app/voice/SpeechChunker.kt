package com.blitz.app.voice

/**
 * Incremental sentence chunker for streaming text-to-speech.
 *
 * Complete sentences are emitted as soon as they are available so speech can
 * start before the SSE stream finishes. Very short fragments are held back to
 * avoid choppy utterances; oversized sentences are split on whitespace.
 */
class SpeechChunker(
    private val minChunkChars: Int = 24,
    private val maxChunkChars: Int = 240,
) {
    private val buffer = StringBuilder()

    fun append(delta: String): List<String> {
        buffer.append(delta)
        val chunks = mutableListOf<String>()
        while (true) {
            val chunk = takeReady() ?: break
            chunks.add(chunk)
        }
        return chunks
    }

    fun flush(): String? {
        val remaining = buffer.toString().trim()
        buffer.clear()
        return remaining.ifBlank { null }
    }

    private fun takeReady(): String? {
        val text = buffer.toString()
        if (text.length >= maxChunkChars) {
            val cut = text.lastIndexOf(' ', startIndex = maxChunkChars)
            val index = if (cut > 0) cut else maxChunkChars
            return consume(index)
        }
        var boundary = -1
        for (index in text.indices) {
            val char = text[index]
            if (char == '\n' || char in ".!?") {
                val next = text.getOrNull(index + 1)
                if (char == '\n' || next == null || next.isWhitespace() || next == '"' || next == ')') {
                    boundary = index + 1
                }
            }
        }
        if (boundary <= 0) return null
        val candidate = text.substring(0, boundary).trim()
        // Hold short fragments unless the stream ended with a newline.
        if (candidate.length < minChunkChars && !text.substring(0, boundary).endsWith("\n")) {
            return null
        }
        return consume(boundary)
    }

    private fun consume(index: Int): String? {
        val chunk = buffer.substring(0, index).trim()
        buffer.delete(0, index)
        return chunk.ifBlank { null }
    }
}
