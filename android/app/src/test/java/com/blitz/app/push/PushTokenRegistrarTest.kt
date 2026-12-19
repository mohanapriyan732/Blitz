package com.blitz.app.push

import com.blitz.app.core.AppResult
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PushTokenRegistrarTest {
    private val api = FakeTokenApi()
    private var device: String? = "device-1"
    private var session = true
    private var token: String? = "token-1"

    private fun registrar() = PushTokenRegistrar(
        deviceId = { device },
        hasSession = { session },
        tokenProvider = { token },
        api = api,
    )

    @Test
    fun `registers the current token for the current device`() = runBlocking {
        registrar().sync()
        assertEquals(listOf("device-1" to "token-1"), api.calls)
    }

    @Test
    fun `does nothing when signed out`() = runBlocking {
        session = false
        registrar().sync()
        assertTrue(api.calls.isEmpty())
    }

    @Test
    fun `does nothing without a device or token`() = runBlocking {
        device = null
        registrar().sync()
        device = "device-1"
        token = null
        registrar().sync()
        assertTrue(api.calls.isEmpty())
    }

    @Test
    fun `token rotation registers the new token`() = runBlocking {
        registrar().sync()
        token = "token-2"
        registrar().sync()
        assertEquals(listOf("device-1" to "token-1", "device-1" to "token-2"), api.calls)
    }

    @Test
    fun `failure is propagated so durable work can retry`() = runBlocking {
        api.result = AppResult.Failure("Network error", retryable = true)
        val result = registrar().sync()
        assertTrue(result is AppResult.Failure)
    }
}

private class FakeTokenApi : PushTokenApi {
    val calls = mutableListOf<Pair<String, String>>()
    var result: AppResult<Unit> = AppResult.Success(Unit)

    override suspend fun setPushToken(deviceId: String, token: String): AppResult<Unit> {
        calls.add(deviceId to token)
        return result
    }
}
