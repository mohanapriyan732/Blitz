package com.blitz.app.auth

import org.junit.Assert.assertEquals
import org.junit.Test
import java.util.Collections.synchronizedList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

class RefreshGuardTest {
    @Test
    fun `only first concurrent caller refreshes after rotation`() {
        val guard = RefreshGuard()
        val current = AtomicReference("r1")
        val refreshes = AtomicInteger(0)
        val start = CountDownLatch(1)
        val done = CountDownLatch(8)
        val outcomes = synchronizedList(mutableListOf<String>())

        val captureLock = Any()
        val captured = CountDownLatch(8)
        val proceed = CountDownLatch(1)
        val threads = (1..8).map {
            Thread {
                start.await()
                val (token, generation) = synchronized(captureLock) {
                    current.get() to guard.generation()
                }
                captured.countDown()
                proceed.await()
                guard.refreshOnce(
                    capturedToken = token,
                    capturedGeneration = generation,
                    currentToken = { current.get() },
                    refresh = {
                        refreshes.incrementAndGet()
                        current.set("r2")
                        "refreshed"
                    },
                    reuse = { "reused" },
                )
                synchronized(outcomes) { outcomes.add("done") }
                done.countDown()
            }
        }
        threads.forEach { it.start() }
        start.countDown()
        // Ensure every caller captured the pre-refresh token/generation so the
        // "only one refresh" property is deterministic, not timing-dependent.
        captured.await()
        proceed.countDown()
        done.await()

        assertEquals(8, outcomes.size)
        assertEquals(1, refreshes.get())
    }

    @Test
    fun `stale token or generation reuses session`() {
        val guard = RefreshGuard()
        val refreshes = AtomicInteger(0)
        assertEquals(
            "reused",
            guard.refreshOnce("old", 0, { "new" }, { refreshes.incrementAndGet(); "refreshed" }) { "reused" },
        )
        assertEquals(0, refreshes.get())
    }

    @Test
    fun `matching token and generation performs refresh once`() {
        val guard = RefreshGuard()
        val refreshes = AtomicInteger(0)
        val result = guard.refreshOnce("r1", guard.generation(), { "r1" }, {
            refreshes.incrementAndGet(); "refreshed"
        }) { "reused" }
        assertEquals("refreshed", result)
        assertEquals(1, refreshes.get())
        assertEquals(1, guard.generation())
    }
}
