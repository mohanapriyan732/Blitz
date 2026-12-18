package com.blitz.app.core.network

import com.blitz.app.auth.SessionManager
import okhttp3.Interceptor
import okhttp3.Response

/** Adds the verified-Supabase access token to every API call. */
class AuthInterceptor(private val session: SessionManager) : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        val builder = chain.request().newBuilder()
        session.accessToken()?.let { builder.addHeader("Authorization", "Bearer $it") }
        return chain.proceed(builder.build())
    }
}
