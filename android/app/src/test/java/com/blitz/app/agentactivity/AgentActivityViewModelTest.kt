package com.blitz.app.agentactivity

import com.blitz.app.core.AppResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class AgentActivityViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repository = FakeActivityRepository()
    private lateinit var viewModel: AgentActivityViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
        viewModel = AgentActivityViewModel(repository, dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `refresh loads real events`() {
        repository.result = AppResult.Success(
            listOf(AgentActivityEvent("1", AgentEventKind.INFO, "Workflow completed"))
        )
        viewModel.refresh()
        assertEquals(1, viewModel.state.value.events.size)
        assertEquals(false, viewModel.state.value.isLoading)
    }

    @Test
    fun `error state is surfaced`() {
        repository.result = AppResult.Failure("offline")
        viewModel.refresh()
        assertEquals("offline", viewModel.state.value.error)
        assertTrue(viewModel.state.value.events.isEmpty())
    }

    @Test
    fun `terminal can expand and collapse`() {
        assertEquals(false, viewModel.state.value.expanded)
        viewModel.toggleExpanded()
        assertEquals(true, viewModel.state.value.expanded)
        viewModel.toggleExpanded()
        assertEquals(false, viewModel.state.value.expanded)
    }
}

private class FakeActivityRepository : AgentActivityRepository {
    var result: AppResult<List<AgentActivityEvent>> = AppResult.Success(emptyList())

    override suspend fun recent(): AppResult<List<AgentActivityEvent>> = result
}
