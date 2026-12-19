package com.blitz.app.push

import java.util.LinkedHashMap

/** Bounded, thread-safe record of notification ids already handled in-process. */
class PushDeduplicator(private val capacity: Int = 64) {
    private val handled = object : LinkedHashMap<String, Boolean>(16, 0.75f, true) {
        override fun removeEldestEntry(
            eldest: MutableMap.MutableEntry<String, Boolean>?,
        ): Boolean = size > capacity
    }

    fun isHandled(id: String): Boolean = synchronized(handled) { handled.containsKey(id) }

    fun markHandled(id: String) {
        synchronized(handled) { handled[id] = true }
    }
}
