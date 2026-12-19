package com.blitz.app.integrations

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Integration
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class IntegrationsViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repository = FakeIntegrationRepository()
    private lateinit var viewModel: IntegrationsViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
        viewModel = IntegrationsViewModel(repository, dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun google(email: String? = "alice@example.com") = Integration(
        id = "i1", provider = "google", externalEmail = email,
    )

    @Test
    fun `load populates connected integrations`() {
        repository.items = listOf(google())
        viewModel.load()
        assertEquals(1, viewModel.state.value.integrations.size)
        assertEquals("alice@example.com", integrationLabel(viewModel.state.value.integrations[0]))
    }

    @Test
    fun `connect exposes the authorization url exactly once`() {
        viewModel.connect()
        assertEquals("https://accounts.google.com/auth", viewModel.state.value.authorizationUrl)
        viewModel.onAuthorizationOpened()
        assertNull(viewModel.state.value.authorizationUrl)
    }

    @Test
    fun `connect failure surfaces an error without a url`() {
        repository.authorizeResult = AppResult.Failure("Google integration is not configured")
        viewModel.connect()
        assertNull(viewModel.state.value.authorizationUrl)
        assertEquals("Google integration is not configured", viewModel.state.value.error)
    }

    @Test
    fun `disconnect removes the integration and reloads`() {
        repository.items = listOf(google())
        viewModel.load()
        viewModel.disconnect("i1")
        assertEquals("i1", repository.disconnected)
        assertTrue(viewModel.state.value.integrations.isEmpty())
        assertEquals("Google disconnected.", viewModel.state.value.status)
    }

    @Test
    fun `list error is shown and retry recovers`() {
        repository.listResult = AppResult.Failure("offline")
        viewModel.load()
        assertEquals("offline", viewModel.state.value.error)

        repository.listResult = null
        repository.items = listOf(google())
        viewModel.load()
        assertNull(viewModel.state.value.error)
        assertEquals(1, viewModel.state.value.integrations.size)
    }
}

private class FakeIntegrationRepository : IntegrationRepository {
    var items = listOf<Integration>()
    var listResult: AppResult<List<Integration>>? = null
    var authorizeResult: AppResult<String> = AppResult.Success("https://accounts.google.com/auth")
    var disconnectResult: AppResult<Unit> = AppResult.Success(Unit)
    var disconnected: String? = null

    override suspend fun list(): AppResult<List<Integration>> =
        listResult ?: AppResult.Success(items)

    override suspend fun authorize(): AppResult<String> = authorizeResult

    override suspend fun disconnect(id: String): AppResult<Unit> {
        disconnected = id
        items = items.filterNot { it.id == id }
        return disconnectResult
    }
}
