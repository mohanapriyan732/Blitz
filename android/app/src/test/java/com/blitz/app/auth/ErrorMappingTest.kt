package com.blitz.app.auth

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.Response

class ErrorMappingTest {
    @Test
    fun `maps api error envelope`() {
        val response = Response.error<Any>(
            401,
            """{"error":{"code":"UNAUTHORIZED","message":"Invalid or expired credentials"}}"""
                .toResponseBody("application/json".toMediaType()),
        )
        val failure = errorFrom(response)
        assertEquals("Invalid or expired credentials", failure.message)
        assertEquals("401", failure.code)
        assertEquals(false, failure.retryable)
    }

    @Test
    fun `maps server errors as retryable`() {
        val response = Response.error<Any>(503, "{}".toResponseBody("application/json".toMediaType()))
        assertTrue(errorFrom(response).retryable)
    }

    @Test
    fun `maps plain text error safely`() {
        val response = Response.error<Any>(500, "boom".toResponseBody("text/plain".toMediaType()))
        assertTrue(errorFrom(response).message.contains("500"))
    }
}
