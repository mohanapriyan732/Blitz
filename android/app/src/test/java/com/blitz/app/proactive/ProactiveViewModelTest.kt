package com.blitz.app.proactive

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.ProactivePreferences
import com.blitz.app.data.model.ProactivePreferencesUpdate
import com.blitz.app.data.model.ProactiveSuggestion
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
class ProactiveViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repository = FakeProactiveRepository()
    private lateinit var viewModel: ProactiveViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
        viewModel = ProactiveViewModel(repository, dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun suggestion(id: String) = ProactiveSuggestion(
        id = id,
        category = "approval_deadline",
        title = "Approval expires soon",
        body = "Decide",
        reason = "Approval $id expires",
    )

    @Test
    fun `load populates suggestions and preferences`() {
        repository.suggestions = listOf(suggestion("s1"))
        repository.preferences = ProactivePreferences(
            enabled = true,
            quietHoursStart = "22:00:00",
            quietHoursEnd = "07:30:00",
        )
        viewModel.load()
        assertEquals(1, viewModel.state.value.suggestions.size)
        assertEquals("22:00", viewModel.state.value.quietStart)
        assertEquals("07:30", viewModel.state.value.quietEnd)
    }

    @Test
    fun `dismiss removes the suggestion`() {
        repository.suggestions = listOf(suggestion("s1"), suggestion("s2"))
        viewModel.load()
        viewModel.dismiss("s1")
        assertEquals(listOf("s2"), viewModel.state.value.suggestions.map { it.id })
        assertEquals("s1", repository.dismissed)
    }

    @Test
    fun `category toggles patch only that field`() {
        viewModel.load()
        viewModel.setApprovals(false)
        assertEquals(ProactivePreferencesUpdate(approvalSuggestions = false), repository.lastUpdate)
        assertEquals(false, viewModel.state.value.preferences?.approvalSuggestions)
    }

    @Test
    fun `invalid quiet hours are rejected without an API call`() {
        viewModel.load()
        repository.lastUpdate = null
        viewModel.setQuietStart("nope")
        viewModel.setQuietEnd("07:00")
        viewModel.saveQuietHours()
        assertTrue(viewModel.state.value.error!!.contains("HH:MM"))
        assertNull(repository.lastUpdate)
    }

    @Test
    fun `valid quiet hours are saved`() {
        viewModel.load()
        viewModel.setQuietStart("22:00")
        viewModel.setQuietEnd("07:00")
        viewModel.saveQuietHours()
        assertEquals("22:00", repository.lastUpdate?.quietHoursStart)
        assertEquals("07:00", repository.lastUpdate?.quietHoursEnd)
        assertEquals("Quiet hours saved.", viewModel.state.value.status)
    }

    @Test
    fun `error is surfaced and retry recovers`() {
        repository.suggestionsResult = AppResult.Failure("offline")
        viewModel.load()
        assertEquals("offline", viewModel.state.value.error)

        repository.suggestionsResult = null
        repository.suggestions = listOf(suggestion("s1"))
        viewModel.load()
        assertNull(viewModel.state.value.error)
        assertEquals(1, viewModel.state.value.suggestions.size)
    }
}

private class FakeProactiveRepository : ProactiveRepository {
    var suggestions = listOf<ProactiveSuggestion>()
    var preferences = ProactivePreferences()
    var suggestionsResult: AppResult<List<ProactiveSuggestion>>? = null
    var updateResult: AppResult<ProactivePreferences>? = null
    var lastUpdate: ProactivePreferencesUpdate? = null
    var dismissed: String? = null

    override suspend fun suggestions(status: String): AppResult<List<ProactiveSuggestion>> =
        suggestionsResult ?: AppResult.Success(suggestions)

    override suspend fun dismiss(id: String): AppResult<Unit> {
        dismissed = id
        suggestions = suggestions.filterNot { it.id == id }
        return AppResult.Success(Unit)
    }

    override suspend fun preferences(): AppResult<ProactivePreferences> =
        AppResult.Success(preferences)

    override suspend fun updatePreferences(
        update: ProactivePreferencesUpdate,
    ): AppResult<ProactivePreferences> {
        lastUpdate = update
        updateResult?.let { return it }
        preferences = preferences.copy(
            enabled = update.enabled ?: preferences.enabled,
            calendarSuggestions = update.calendarSuggestions ?: preferences.calendarSuggestions,
            approvalSuggestions = update.approvalSuggestions ?: preferences.approvalSuggestions,
            workflowSuggestions = update.workflowSuggestions ?: preferences.workflowSuggestions,
            goalSuggestions = update.goalSuggestions ?: preferences.goalSuggestions,
            quietHoursStart = update.quietHoursStart ?: preferences.quietHoursStart,
            quietHoursEnd = update.quietHoursEnd ?: preferences.quietHoursEnd,
        )
        return AppResult.Success(preferences)
    }
}
