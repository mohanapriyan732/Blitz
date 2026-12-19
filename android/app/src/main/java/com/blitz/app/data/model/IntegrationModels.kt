package com.blitz.app.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class Integration(
    val id: String,
    val provider: String,
    @SerialName("external_email") val externalEmail: String? = null,
    val scopes: List<String> = emptyList(),
    val status: String = "active",
    @SerialName("connected_at") val connectedAt: String = "",
    @SerialName("updated_at") val updatedAt: String = "",
)

@Serializable
data class IntegrationAuthorize(
    @SerialName("authorization_url") val authorizationUrl: String,
    @SerialName("expires_at") val expiresAt: String = "",
)
