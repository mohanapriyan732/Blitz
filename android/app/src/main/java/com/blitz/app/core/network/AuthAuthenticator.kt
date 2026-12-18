package com.blitz.app.core.network

import com.blitz.app.auth.SessionManager
import okhttp3.Authenticator
import okhttp3.Request
import okhttp3.Response
import okhttp3.Route

/** Refreshes an expired Supabase session once, then retries the request. */
class AuthAuthenticator(private val session: SessionManager) : Authenticator {
    override fun authenticate(route: Route?, response: Response): Request? {
        if (response.request.header("X-Blitz-Refreshed") != null) return null
        val refreshed = session.refreshBlocking() ?: run {
            session.clear()
            return null
        }
        session.save(refreshed)
        return response.request.newBuilder()
            .removeHeader("Authorization")
            .addHeader("Authorization", "Bearer ${refreshed.accessToken}")
            .addHeader("X-Blitz-Refreshed", "1")
            .build()
    }
}
