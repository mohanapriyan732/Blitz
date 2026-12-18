package com.blitz.app.auth

/** Coordinates concurrent token refreshes from parallel 401 responses. */
class RefreshGuard {
    private var generation = 0

    fun generation(): Int = synchronized(this) { generation }

    /**
     * Only the caller that observed both the current refresh token and the
     * current generation performs a network refresh. Everyone else reuses the
     * session already rotated by the winner.
     */
    fun <T> refreshOnce(
        capturedToken: String?,
        capturedGeneration: Int,
        currentToken: () -> String?,
        refresh: () -> T?,
        reuse: () -> T?,
    ): T? = synchronized(this) {
        val current = currentToken()
        when {
            current == null -> null
            current != capturedToken || capturedGeneration != generation -> reuse()
            else -> {
                generation++
                refresh()
            }
        }
    }
}
