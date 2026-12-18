package com.blitz.app.auth

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.blitz.app.BuildConfig
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class Tokens(
    val accessToken: String,
    val refreshToken: String?,
    val expiresIn: Long,
)

sealed interface SessionState {
    data object SignedOut : SessionState
    data class SignedIn(val userId: String, val email: String?) : SessionState
}

/** Keystore-backed session storage. No token is ever logged. */
class SessionManager(context: Context) {
    private val prefs: SharedPreferences = run {
        val masterKey = MasterKey.Builder(context)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        EncryptedSharedPreferences.create(
            context,
            "blitz_secure",
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    private val _state = MutableStateFlow<SessionState>(SessionState.SignedOut)
    val state: StateFlow<SessionState> = _state.asStateFlow()

    private val refreshClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS)
        .build()

    init {
        val access = accessToken()
        if (!access.isNullOrBlank()) {
            val claims = parseClaims(access)
            _state.value = SessionState.SignedIn(
                userId = claims.first.orEmpty(),
                email = claims.second,
            )
        }
    }

    fun accessToken(): String? = prefs.getString(KEY_ACCESS, null)?.takeIf { it.isNotBlank() }
    fun currentUserId(): String? = accessToken()?.let { parseClaims(it).first }

    fun refreshToken(): String? = prefs.getString(KEY_REFRESH, null)?.takeIf { it.isNotBlank() }

    fun saveDeviceId(id: String) = prefs.edit().putString(KEY_DEVICE_ID, id).apply()

    fun deviceId(): String? = prefs.getString(KEY_DEVICE_ID, null)

    fun save(tokens: Tokens) {
        val previousUserId = accessToken()?.let { parseClaims(it).first }
        val newUserId = parseClaims(tokens.accessToken).first
        val editor = prefs.edit()
            .putString(KEY_ACCESS, tokens.accessToken)
            .putLong(KEY_EXPIRES_AT, System.currentTimeMillis() + tokens.expiresIn * 1000)
        if (tokens.refreshToken != null) editor.putString(KEY_REFRESH, tokens.refreshToken)
        // Never reuse a previous user's registered device after account switch.
        if (previousUserId != null && newUserId != previousUserId) {
            editor.remove(KEY_DEVICE_ID)
        }
        editor.apply()
        _state.value = SessionState.SignedIn(
            userId = newUserId.orEmpty(),
            email = parseClaims(tokens.accessToken).second,
        )
    }

    fun clear() {
        prefs.edit().clear().apply()
        _state.value = SessionState.SignedOut
    }

    fun isExpired(): Boolean =
        prefs.getLong(KEY_EXPIRES_AT, 0L) <= System.currentTimeMillis() + 30_000

    private val refreshGuard = RefreshGuard()

    /** Blocking refresh for OkHttp authenticator; never called on Main. */
    fun refreshBlocking(): Tokens? {
        val captured = refreshToken() ?: return null
        val capturedGeneration = refreshGuard.generation()
        return refreshGuard.refreshOnce(
            capturedToken = captured,
            capturedGeneration = capturedGeneration,
            currentToken = { refreshToken() },
            refresh = { performRefresh(captured) },
            reuse = {
                // Another request rotated the token while this caller waited.
                val access = accessToken() ?: return@refreshOnce null
                val current = refreshToken() ?: return@refreshOnce null
                val remaining =
                    ((prefs.getLong(KEY_EXPIRES_AT, 0L) - System.currentTimeMillis()) / 1000)
                        .coerceAtLeast(0)
                Tokens(access, current, remaining)
            },
        )
    }

    private fun performRefresh(refresh: String): Tokens? {
        val supabase = BuildConfig.SUPABASE_URL.trimEnd('/')
        val anon = BuildConfig.SUPABASE_ANON_KEY
        if (supabase.isBlank() || anon.isBlank()) return null

        val body = JSONObject().put("refresh_token", refresh).toString()
            .toRequestBody("application/json".toMediaType())
        val request = Request.Builder()
            .url("$supabase/auth/v1/token?grant_type=refresh_token")
            .addHeader("apikey", anon)
            .addHeader("Content-Type", "application/json")
            .post(body)
            .build()
        return try {
            refreshClient.newCall(request).execute().use { response ->
                if (!response.isSuccessful) return null
                val json = JSONObject(response.body?.string().orEmpty())
                val access = json.optString("access_token").takeIf { it.isNotBlank() } ?: return null
                val nextRefresh = json.optString("refresh_token").takeIf { it.isNotBlank() }
                Tokens(access, nextRefresh, json.optLong("expires_in", 3600))
            }
        } catch (_: Exception) {
            null
        }
    }

    companion object {
        /** Decode JWT payload claims without verifying (verification is server-side). */
        fun parseClaims(token: String): Pair<String?, String?> = try {
            val payload = token.substringAfter('.').substringBefore('.')
            val decoded = java.util.Base64.getUrlDecoder().decode(payload)
            val json = kotlinx.serialization.json.Json
                .parseToJsonElement(String(decoded, Charsets.UTF_8))
                .jsonObject
            json["sub"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() } to
                json["email"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() }
        } catch (_: Exception) {
            null to null
        }

        const val KEY_ACCESS = "access_token"
        const val KEY_REFRESH = "refresh_token"
        const val KEY_DEVICE_ID = "device_id"
        const val KEY_EXPIRES_AT = "expires_at"
    }
}
