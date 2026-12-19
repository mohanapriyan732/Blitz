package com.blitz.app.memory

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Memory
import com.blitz.app.data.model.MemoryPreferences
import com.blitz.app.data.model.Page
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
class MemoryViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repository = FakeMemoryRepository()
    private lateinit var viewModel: MemoryViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
        viewModel = MemoryViewModel(repository, dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun memory(
        id: String,
        content: String,
        kind: String = "fact",
        origin: String = "explicit",
        confidence: Double? = null,
    ) = Memory(
        id = id,
        kind = kind,
        content = content,
        origin = origin,
        confidence = confidence,
    )

    @Test
    fun `load populates items`() {
        repository.items = listOf(memory("1", "likes tea"))
        viewModel.load()
        assertEquals(1, viewModel.state.value.items.size)
        assertFalse(viewModel.state.value.isLoading)
    }

    @Test
    fun `category filter is passed to the repository`() {
        viewModel.setKind("goal")
        assertEquals("goal", repository.lastKind)
    }

    @Test
    fun `search passes the query`() {
        viewModel.setQuery("hiking")
        viewModel.search()
        assertEquals("hiking", repository.lastQuery)
    }

    @Test
    fun `archived filter toggles`() {
        viewModel.setArchived(true)
        assertTrue(viewModel.state.value.archived)
        assertTrue(repository.lastArchived)
        viewModel.setArchived(false)
        assertFalse(repository.lastArchived)
    }

    @Test
    fun `edit updates the item in place`() {
        repository.items = listOf(memory("1", "old"))
        viewModel.load()
        viewModel.edit("1", "new", "preference", 5)
        val updated = viewModel.state.value.items.first()
        assertEquals("new", updated.content)
        assertEquals("user_corrected", updated.origin)
        assertEquals("Memory updated.", viewModel.state.value.status)
    }

    @Test
    fun `archive removes the memory from the active list`() {
        repository.items = listOf(memory("1", "archive me"), memory("2", "keep"))
        viewModel.load()
        viewModel.archive("1")
        assertEquals(listOf("2"), viewModel.state.value.items.map { it.id })
        assertEquals("Memory archived.", viewModel.state.value.status)
    }

    @Test
    fun `permanent delete removes the memory`() {
        repository.items = listOf(memory("1", "delete me"))
        viewModel.load()
        viewModel.delete("1", permanent = true)
        assertTrue(viewModel.state.value.items.isEmpty())
        assertEquals("Memory deleted permanently.", viewModel.state.value.status)
        assertTrue(repository.lastPermanent)
    }

    @Test
    fun `clear all requires an explicit confirmation step`() {
        repository.items = listOf(memory("1", "a"), memory("2", "b"))
        viewModel.load()
        viewModel.requestClearAll()
        assertTrue(viewModel.state.value.confirmClearAll)
        assertEquals(0, repository.clearCalls)

        viewModel.clearAll()
        assertEquals(1, repository.clearCalls)
        assertFalse(viewModel.state.value.confirmClearAll)
        assertTrue(viewModel.state.value.items.isEmpty())
    }

    @Test
    fun `dismissing clear all does not delete`() {
        viewModel.requestClearAll()
        viewModel.dismissClearAll()
        assertFalse(viewModel.state.value.confirmClearAll)
        assertEquals(0, repository.clearCalls)
    }

    @Test
    fun `auto extraction preference is loaded and persisted`() {
        viewModel.loadPreferences()
        assertTrue(viewModel.state.value.preferences?.autoExtraction == true)

        viewModel.setAutoExtraction(false)
        assertEquals(false, viewModel.state.value.preferences?.autoExtraction)
        assertEquals(false, repository.preferences.autoExtraction)
    }

    @Test
    fun `error is surfaced and retry reloads`() {
        repository.listResult = AppResult.Failure("offline")
        viewModel.load()
        assertEquals("offline", viewModel.state.value.error)

        repository.listResult = null
        repository.items = listOf(memory("1", "back"))
        viewModel.load()
        assertNull(viewModel.state.value.error)
        assertEquals(1, viewModel.state.value.items.size)
    }

    @Test
    fun `inferred memories keep origin and confidence for display`() {
        repository.items = listOf(
            memory("1", "inferred thing", origin = "inferred", confidence = 0.6)
        )
        viewModel.load()
        val item = viewModel.state.value.items.first()
        assertEquals("inferred", item.origin)
        assertEquals(0.6, item.confidence ?: 0.0, 0.0001)
    }
}

private class FakeMemoryRepository : MemoryRepository {
    var items = listOf<Memory>()
    var preferences = MemoryPreferences(autoExtraction = true)
    var lastKind: String? = null
    var lastQuery = ""
    var lastArchived = false
    var lastPermanent = false
    var clearCalls = 0
    var listResult: AppResult<Page<Memory>>? = null

    override suspend fun list(
        kind: String?,
        query: String,
        archived: Boolean,
        limit: Int,
        offset: Int,
    ): AppResult<Page<Memory>> {
        lastKind = kind
        lastQuery = query
        lastArchived = archived
        return listResult
            ?: AppResult.Success(Page(items = items, limit = limit, offset = offset))
    }

    override suspend fun update(
        id: String,
        content: String,
        kind: String?,
        importance: Int?,
    ): AppResult<Memory> = AppResult.Success(
        Memory(
            id = id,
            kind = kind ?: "fact",
            content = content,
            importance = importance ?: 3,
            origin = "user_corrected",
        )
    )

    override suspend fun archive(id: String): AppResult<Memory> {
        items = items.filterNot { it.id == id }
        return AppResult.Success(Memory(id = id, kind = "fact", content = "archived"))
    }

    override suspend fun delete(id: String, permanent: Boolean): AppResult<Unit> {
        lastPermanent = permanent
        items = items.filterNot { it.id == id }
        return AppResult.Success(Unit)
    }

    override suspend fun clearAll(): AppResult<Int> {
        clearCalls++
        val count = items.size
        items = emptyList()
        return AppResult.Success(count)
    }

    override suspend fun preferences(): AppResult<MemoryPreferences> =
        AppResult.Success(preferences)

    override suspend fun setAutoExtraction(enabled: Boolean): AppResult<MemoryPreferences> {
        preferences = preferences.copy(autoExtraction = enabled)
        return AppResult.Success(preferences)
    }
}
