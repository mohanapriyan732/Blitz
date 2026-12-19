package com.blitz.app.core.network

import com.blitz.app.BuildConfig
import com.blitz.app.auth.AuthApi
import com.blitz.app.auth.SessionManager
import com.blitz.app.data.model.Approval
import com.blitz.app.data.model.AppNotification
import com.blitz.app.data.model.ChatResponse
import com.blitz.app.data.model.Conversation
import com.blitz.app.data.model.DeviceCommand
import com.blitz.app.data.model.DeviceCreate
import com.blitz.app.data.model.Integration
import com.blitz.app.data.model.IntegrationAuthorize
import com.blitz.app.data.model.DeviceAck
import com.blitz.app.data.model.Me
import com.blitz.app.data.model.Memory
import com.blitz.app.data.model.MemoryClearResult
import com.blitz.app.data.model.MemoryPreferences
import com.blitz.app.data.model.MemoryPreferencesUpdate
import com.blitz.app.data.model.MemoryUpdate
import com.blitz.app.data.model.Message
import com.blitz.app.data.model.NotificationPreferences
import com.blitz.app.data.model.NotificationPreferencesUpdate
import com.blitz.app.data.model.Page
import com.blitz.app.data.model.PlanClarifyRequest
import com.blitz.app.data.model.PlanDraft
import com.blitz.app.data.model.PlanExecution
import com.blitz.app.data.model.PlanPreviewRequest
import com.blitz.app.data.model.ProactivePreferences
import com.blitz.app.data.model.ProactivePreferencesUpdate
import com.blitz.app.data.model.ProactiveSuggestion
import com.blitz.app.data.model.Project
import com.blitz.app.data.model.ProjectCreateRequest
import com.blitz.app.data.model.ProjectNoteRequest
import com.blitz.app.data.model.ProjectTaskNote
import com.blitz.app.data.model.ProjectTaskRequest
import com.blitz.app.data.model.ProjectVerifyRequest
import com.blitz.app.data.model.PushTokenUpdate
import com.blitz.app.data.model.StreamError
import com.blitz.app.data.model.Workflow
import com.blitz.app.data.model.WorkflowExecution
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.ResponseBody
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Path
import retrofit2.http.Query
import retrofit2.http.Streaming
import java.util.concurrent.TimeUnit

interface BlitzApi {
    @GET("v1/me")
    suspend fun me(): Response<Me>

    @POST("v1/devices")
    suspend fun registerDevice(@Body body: DeviceCreate): Response<com.blitz.app.data.model.Device>

    @retrofit2.http.DELETE("v1/devices/{deviceId}")
    suspend fun deactivateDevice(@Path("deviceId") deviceId: String): Response<Void>

    @PUT("v1/devices/{deviceId}/push-token")
    suspend fun registerPushToken(
        @Path("deviceId") deviceId: String,
        @Body body: PushTokenUpdate,
    ): Response<Void>

    @DELETE("v1/devices/{deviceId}/push-token")
    suspend fun unregisterPushToken(@Path("deviceId") deviceId: String): Response<Void>

    @POST("v1/conversations")
    suspend fun createConversation(@Body body: Map<String, String>): Response<Conversation>

    @GET("v1/conversations")
    suspend fun conversations(@Query("limit") limit: Int = 50): Response<Page<Conversation>>

    @GET("v1/conversations/{id}")
    suspend fun conversation(@Path("id") id: String): Response<Conversation>

    @retrofit2.http.DELETE("v1/conversations/{id}")
    suspend fun deleteConversation(@Path("id") id: String): Response<Void>

    @POST("v1/conversations/{id}/messages")
    suspend fun createMessage(
        @Path("id") id: String,
        @Body body: Map<String, String>,
    ): Response<Message>

    @GET("v1/conversations/{id}/messages")
    suspend fun messages(
        @Path("id") id: String,
        @Query("limit") limit: Int = 100,
    ): Response<Page<Message>>

    @POST("v1/conversations/{id}/chat")
    suspend fun chat(
        @Path("id") id: String,
        @Body body: Map<String, String>,
    ): Response<ChatResponse>

    @Streaming
    @POST("v1/conversations/{id}/chat/stream")
    suspend fun chatStream(
        @Path("id") id: String,
        @Body body: Map<String, String>,
    ): Response<ResponseBody>

    @GET("v1/workflows")
    suspend fun workflows(@Query("limit") limit: Int = 50): Response<Page<Workflow>>

    @GET("v1/workflows/{id}")
    suspend fun workflow(@Path("id") id: String): Response<Workflow>

    @GET("v1/workflows/{id}/executions")
    suspend fun executions(@Path("id") id: String): Response<Page<WorkflowExecution>>

    @GET("v1/approvals")
    suspend fun approvals(@Query("limit") limit: Int = 50): Response<Page<Approval>>

    @GET("v1/approvals/{id}")
    suspend fun approval(@Path("id") id: String): Response<Approval>

    @POST("v1/approvals/{id}/approve")
    suspend fun approve(@Path("id") id: String): Response<Approval>

    @POST("v1/approvals/{id}/reject")
    suspend fun reject(@Path("id") id: String): Response<Approval>

    @GET("v1/notifications")
    suspend fun notifications(@Query("limit") limit: Int = 50): Response<Page<AppNotification>>

    @GET("v1/notifications/{id}")
    suspend fun notification(@Path("id") id: String): Response<AppNotification>

    @GET("v1/notifications/preferences")
    suspend fun notificationPreferences(): Response<NotificationPreferences>

    @PATCH("v1/notifications/preferences")
    suspend fun updateNotificationPreferences(
        @Body body: NotificationPreferencesUpdate,
    ): Response<NotificationPreferences>

    @POST("v1/notifications/{id}/read")
    suspend fun markRead(@Path("id") id: String): Response<AppNotification>

    @POST("v1/notifications/read-all")
    suspend fun markAllRead(): Response<Map<String, Int>>

    @GET("v1/devices/commands")
    suspend fun commands(@Query("limit") limit: Int = 50): Response<Page<DeviceCommand>>    @POST("v1/devices/commands/poll")
    suspend fun pollCommands(
        @Query("device_id") deviceId: String,
        @Query("limit") limit: Int = 20,
    ): Response<List<DeviceCommand>>

    @POST("v1/devices/commands/{id}/ack")
    suspend fun acknowledge(
        @Path("id") id: String,
        @Query("device_id") deviceId: String,
        @Body body: DeviceAck,
    ): Response<DeviceCommand>

    @GET("v1/memories")
    suspend fun memories(
        @Query("limit") limit: Int = 50,
        @Query("offset") offset: Int = 0,
        @Query("kind") kind: String? = null,
        @Query("q") query: String? = null,
        @Query("archived") archived: Boolean = false,
    ): Response<Page<Memory>>

    @GET("v1/memories/{id}")
    suspend fun memory(@Path("id") id: String): Response<Memory>

    @PATCH("v1/memories/{id}")
    suspend fun updateMemory(
        @Path("id") id: String,
        @Body body: MemoryUpdate,
    ): Response<Memory>

    @POST("v1/memories/{id}/archive")
    suspend fun archiveMemory(@Path("id") id: String): Response<Memory>

    @DELETE("v1/memories/{id}")
    suspend fun deleteMemory(@Path("id") id: String): Response<Void>

    @DELETE("v1/memories/{id}/permanent")
    suspend fun permanentlyDeleteMemory(@Path("id") id: String): Response<Void>

    @DELETE("v1/memories")
    suspend fun clearMemories(): Response<MemoryClearResult>

    @GET("v1/memories/preferences")
    suspend fun memoryPreferences(): Response<MemoryPreferences>

    @PATCH("v1/memories/preferences")
    suspend fun updateMemoryPreferences(
        @Body body: MemoryPreferencesUpdate,
    ): Response<MemoryPreferences>

    @GET("v1/integrations")
    suspend fun integrations(): Response<List<Integration>>

    @POST("v1/integrations/google/authorize")
    suspend fun authorizeGoogle(): Response<IntegrationAuthorize>

    @DELETE("v1/integrations/{id}")
    suspend fun disconnectIntegration(@Path("id") id: String): Response<Void>

    @POST("v1/plans/preview")
    suspend fun previewPlan(@Body body: PlanPreviewRequest): Response<PlanDraft>

    @GET("v1/plans")
    suspend fun plans(
        @Query("limit") limit: Int = 50,
        @Query("offset") offset: Int = 0,
    ): Response<Page<PlanDraft>>

    @GET("v1/plans/{id}")
    suspend fun plan(@Path("id") id: String): Response<PlanDraft>

    @POST("v1/plans/{id}/clarify")
    suspend fun clarifyPlan(
        @Path("id") id: String,
        @Body body: PlanClarifyRequest,
    ): Response<PlanDraft>

    @POST("v1/plans/{id}/execute")
    suspend fun executePlan(@Path("id") id: String): Response<PlanExecution>

    @DELETE("v1/plans/{id}")
    suspend fun discardPlan(@Path("id") id: String): Response<Void>

    @GET("v1/proactive/suggestions")
    suspend fun proactiveSuggestions(
        @Query("status") status: String = "pending",
        @Query("limit") limit: Int = 50,
        @Query("offset") offset: Int = 0,
    ): Response<Page<ProactiveSuggestion>>

    @POST("v1/proactive/suggestions/{id}/dismiss")
    suspend fun dismissSuggestion(@Path("id") id: String): Response<Void>

    @GET("v1/proactive/preferences")
    suspend fun proactivePreferences(): Response<ProactivePreferences>

    @PATCH("v1/proactive/preferences")
    suspend fun updateProactivePreferences(
        @Body body: ProactivePreferencesUpdate,
    ): Response<ProactivePreferences>

    @GET("v1/projects")
    suspend fun projects(
        @Query("limit") limit: Int = 50,
        @Query("offset") offset: Int = 0,
    ): Response<Page<Project>>

    @GET("v1/projects/{id}")
    suspend fun project(@Path("id") id: String): Response<Project>

    @POST("v1/projects")
    suspend fun createProject(@Body body: ProjectCreateRequest): Response<Project>

    @POST("v1/projects/{id}/tasks")
    suspend fun addProjectTask(
        @Path("id") id: String,
        @Body body: ProjectTaskRequest,
    ): Response<Project>

    @POST("v1/projects/{id}/tasks/{taskId}/approve")
    suspend fun approveProjectTask(
        @Path("id") id: String,
        @Path("taskId") taskId: String,
    ): Response<Project>

    @POST("v1/projects/{id}/tasks/{taskId}/complete")
    suspend fun completeProjectTask(
        @Path("id") id: String,
        @Path("taskId") taskId: String,
        @Body body: ProjectTaskNote,
    ): Response<Project>

    @POST("v1/projects/{id}/tasks/{taskId}/retry")
    suspend fun retryProjectTask(
        @Path("id") id: String,
        @Path("taskId") taskId: String,
    ): Response<Project>

    @POST("v1/projects/{id}/pause")
    suspend fun pauseProject(@Path("id") id: String): Response<Project>

    @POST("v1/projects/{id}/resume")
    suspend fun resumeProject(@Path("id") id: String): Response<Project>

    @POST("v1/projects/{id}/cancel")
    suspend fun cancelProject(@Path("id") id: String): Response<Project>

    @POST("v1/projects/{id}/verify")
    suspend fun verifyProject(
        @Path("id") id: String,
        @Body body: ProjectVerifyRequest,
    ): Response<Project>

    @POST("v1/projects/{id}/notes")
    suspend fun addProjectNote(
        @Path("id") id: String,
        @Body body: ProjectNoteRequest,
    ): Response<Project>
}

object NetworkModule {
    private val json = kotlinx.serialization.json.Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    fun create(session: SessionManager): BlitzApi {
        val logging = HttpLoggingInterceptor().apply {
            level = if (BuildConfig.DEBUG) HttpLoggingInterceptor.Level.BASIC
            else HttpLoggingInterceptor.Level.NONE
        }
        val client = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .callTimeout(120, TimeUnit.SECONDS)
            .addInterceptor(AuthInterceptor(session))
            .authenticator(AuthAuthenticator(session))
            .addInterceptor(logging)
            .build()
        return Retrofit.Builder()
            .baseUrl(ensureTrailingSlash(BuildConfig.API_BASE_URL))
            .client(client)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(BlitzApi::class.java)
    }

    fun createAuthApi(): AuthApi {
        val base = BuildConfig.SUPABASE_URL.trimEnd('/')
        return Retrofit.Builder()
            .baseUrl(ensureTrailingSlash(base.ifBlank { "https://invalid.local/" }))
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(AuthApi::class.java)
    }

    private fun ensureTrailingSlash(url: String): String =
        if (url.endsWith("/")) url else "$url/"
}
