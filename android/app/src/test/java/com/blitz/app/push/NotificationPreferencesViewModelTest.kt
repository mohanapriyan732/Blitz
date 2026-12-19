package com.blitz.app.push

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.NotificationPreferences
import com.blitz.app.data.model.NotificationPreferencesUpdate
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class NotificationPreferencesViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repository = FakePreferencesRepository()
    private lateinit var viewModel: NotificationPreferencesViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
        viewModel = NotificationPreferencesViewModel(repository, dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `load populates server preferences`() {
        repository.preferences = NotificationPreferences(pushEnabled = false)
        viewModel.load()
        assertEquals(false, viewModel.state.value.preferences?.pushEnabled)
    }

    @Test
    fun `each toggle patches only its category`() {
        viewModel.load()
        viewModel.setApprovalRequired(false)
        assertEquals(
            NotificationPreferencesUpdate(approvalRequired = false),
            repository.lastUpdate,
        )
        assertFalse(viewModel.state.value.preferences!!.approvalRequired)

        viewModel.setPushEnabled(false)
        assertEquals(NotificationPreferencesUpdate(pushEnabled = false), repository.lastUpdate)
        assertFalse(viewModel.state.value.preferences!!.pushEnabled)
    }

    @Test
    fun `error is surfaced and retry reloads`() {
        repository.getResult = AppResult.Failure("offline")
        viewModel.load()
        assertEquals("offline", viewModel.state.value.error)

        repository.getResult = null
        viewModel.load()
        assertNull(viewModel.state.value.error)
        assertTrue(viewModel.state.value.preferences != null)
    }

    @Test
    fun `update failure keeps the previous preferences`() {
        viewModel.load()
        repository.updateResult = AppResult.Failure("offline")
        viewModel.setWorkflowFailed(false)
        assertEquals("offline", viewModel.state.value.error)
        assertEquals(true, viewModel.state.value.preferences?.workflowFailed)
    }
}

private class FakePreferencesRepository : NotificationPreferencesRepository {
    var preferences = NotificationPreferences()
    var getResult: AppResult<NotificationPreferences>? = null
    var updateResult: AppResult<NotificationPreferences>? = null
    var lastUpdate: NotificationPreferencesUpdate? = null

    override suspend fun get(): AppResult<NotificationPreferences> =
        getResult ?: AppResult.Success(preferences)

    override suspend fun update(
        update: NotificationPreferencesUpdate,
    ): AppResult<NotificationPreferences> {
        lastUpdate = update
        updateResult?.let { return it }
        preferences = preferences.copy(
            pushEnabled = update.pushEnabled ?: preferences.pushEnabled,
            workflowCompleted = update.workflowCompleted ?: preferences.workflowCompleted,
            workflowFailed = update.workflowFailed ?: preferences.workflowFailed,
            approvalRequired = update.approvalRequired ?: preferences.approvalRequired,
            automation = update.automation ?: preferences.automation,
            systemAlert = update.systemAlert ?: preferences.systemAlert,
        )
        return AppResult.Success(preferences)
    }
}
