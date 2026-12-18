package com.blitz.app.auth

import com.blitz.app.BuildConfig
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.Device
import com.blitz.app.data.model.DeviceCreate
import com.blitz.app.data.model.ApiErrorResponse
import com.blitz.app.data.model.Me
import com.blitz.app.data.model.Profile
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.Headers
import retrofit2.http.POST
import retrofit2.http.Query

@Serializable
data class SupabaseTokenResponse(
    @SerialName("access_token") val accessToken: String? = null,
    @SerialName("refresh_token") val refreshToken: String? = null,
    @SerialName("expires_in") val expiresIn: Long = 3600,
    @SerialName("token_type") val tokenType: String? = null,
)

interface AuthApi {
    @POST("auth/v1/token")
    @Headers("Content-Type: application/json")
    suspend fun signIn(
        @Query("grant_type") grantType: String = "password",
        @Header("apikey") apikey: String,
        @Body body: Map<String, String>,
    ): Response<SupabaseTokenResponse>

    @GET("auth/v1/user")
    suspend fun currentUser(@Header("apikey") apikey: String): Response<Me>
}

fun errorFrom(response: Response<*>): AppResult.Failure {
    val code = response.code()
    val message = try {
        val error = response.errorBody()?.string().orEmpty()
        kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
            .decodeFromString<ApiErrorResponse>(error).error.message
    } catch (_: Exception) {
        "Request failed ($code)"
    }
    return AppResult.Failure(message = message, code = code.toString(), retryable = code >= 500 || code == 429)
}

class AuthRepository(
    private val authApi: AuthApi,
    private val apiService: BlitzApi,
    private val session: SessionManager,
    private val anonKey: String = BuildConfig.SUPABASE_ANON_KEY,
) {
    suspend fun signIn(email: String, password: String): AppResult<Unit> {
        if (anonKey.isBlank()) return AppResult.Failure("Supabase anon key is not configured")
        return try {
            val response = authApi.signIn(
                apikey = anonKey,
                body = mapOf("email" to email, "password" to password),
            )
            if (!response.isSuccessful) return errorFrom(response)
            val body = response.body() ?: return AppResult.Failure("Empty sign-in response")
            val access = body.accessToken ?: return AppResult.Failure("Missing access token")
            session.save(
                Tokens(access, body.refreshToken, body.expiresIn)
            )
            AppResult.Success(Unit)
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Sign-in failed")
        }
    }

    suspend fun me(): AppResult<Me> {
        return try {
            val response = apiService.me()
            if (!response.isSuccessful) errorFrom(response)
            else {
                val body = response.body()
                    ?: return AppResult.Failure("Empty profile response")
                AppResult.Success(body)
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun registerDevice(name: String, sdk: Int): AppResult<Device> {
        return try {
            val response = apiService.registerDevice(
                DeviceCreate(
                    deviceName = name,
                    platform = "android",
                    androidSdk = sdk,
                    timezone = java.util.TimeZone.getDefault().id,
                )
            )
            if (!response.isSuccessful) errorFrom(response)
            else {
                val body = response.body()
                    ?: return AppResult.Failure("Empty device response")
                AppResult.Success(body)
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun signOut(deviceId: String?): AppResult<Unit> {
        deviceId?.let {
            try { apiService.deactivateDevice(it) } catch (_: Exception) { }
        }
        session.clear()
        return AppResult.Success(Unit)
    }
}
