package com.blitz.app.auth

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class JwtClaimParsingTest {
    @Test
    fun `parses payload claims without verification`() {
        // header.payload.signature; payload is base64url of {"sub":"u-1","email":"a@b.c"}
        val payload = "{\"sub\":\"u-1\",\"email\":\"a@b.c\"}"
        val encoded = java.util.Base64.getUrlEncoder().withoutPadding()
            .encodeToString(payload.toByteArray())
        val token = "header.$encoded.signature"
        assertEquals(
            Pair("u-1", "a@b.c"),
            SessionManager.parseClaims(token),
        )
    }

    @Test
    fun `malformed token returns null claims`() {
        assertNull(SessionManager.parseClaims("not-a-jwt").first)
    }
}
