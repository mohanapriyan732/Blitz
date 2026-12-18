package com.blitz.app.conversation

/**
 * Incremental Server-Sent Events parser.
 *
 * Network chunks do not align with event boundaries, so bytes are buffered
 * until a blank line terminates an event. [flush] handles a final event that
 * arrived without a trailing blank line.
 */
class SseParser {
    private val buffer = StringBuilder()

    data class Event(val name: String, val data: String)

    fun feed(chunk: String): List<Event> {
        buffer.append(chunk)
        return drain(keepLast = true)
    }

    fun flush(): List<Event> = drain(keepLast = false)

    private fun drain(keepLast: Boolean): List<Event> {
        val events = mutableListOf<Event>()
        while (true) {
            val boundary = findBoundary() ?: break
            val raw = buffer.substring(0, boundary.first)
            buffer.delete(0, boundary.second)
            parse(raw)?.let(events::add)
        }
        if (!keepLast && buffer.isNotBlank()) {
            parse(buffer.toString())?.let(events::add)
            buffer.clear()
        }
        return events
    }

    private fun findBoundary(): Pair<Int, Int>? {
        val text = buffer.toString()
        val lf = text.indexOf("\n\n")
        val crlf = text.indexOf("\r\n\r\n")
        return when {
            crlf >= 0 && (lf < 0 || crlf < lf) -> crlf to crlf + 4
            lf >= 0 -> lf to lf + 2
            else -> null
        }
    }

    private fun parse(raw: String): Event? {
        var name = "message"
        val data = StringBuilder()
        raw.lineSequence().forEach { line ->
            when {
                line.startsWith("event:") -> name = line.removePrefix("event:").trim()
                line.startsWith("data:") -> {
                    if (data.isNotEmpty()) data.append('\n')
                    data.append(line.removePrefix("data:").trimStart())
                }
                line.startsWith(":") || line.isBlank() -> Unit
            }
        }
        return if (data.isEmpty()) null else Event(name, data.toString())
    }
}
