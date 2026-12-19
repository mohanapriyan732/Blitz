package com.blitz.app.projects

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Project
import com.blitz.app.data.model.ProjectSummary
import com.blitz.app.data.model.ProjectTask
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
class ProjectsViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repository = FakeProjectsRepository()
    private lateinit var viewModel: ProjectsViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
        viewModel = ProjectsViewModel(repository, dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `load lists projects`() {
        repository.projects = mutableListOf(Project(id = "p1", title = "Launch"))
        viewModel.load()
        assertEquals(listOf("p1"), viewModel.state.value.projects.map { it.id })
    }

    @Test
    fun `open loads the detail`() {
        viewModel.open("p1")
        assertEquals("p1", viewModel.state.value.selected?.id)
        viewModel.close()
        assertNull(viewModel.state.value.selected)
    }

    @Test
    fun `create validates and clears the form`() {
        viewModel.create()
        assertTrue(viewModel.state.value.error!!.contains("required"))

        viewModel.setTitle("Launch")
        viewModel.setGoal("Ship the launch")
        viewModel.setCriteria("Tests pass")
        viewModel.create()
        assertEquals("Launch", repository.lastCreatedTitle)
        assertEquals("", viewModel.state.value.title)
        assertEquals("Project created.", viewModel.state.value.status)
    }

    @Test
    fun `add task requires a title and reloads detail`() {
        repository.detail = Project(id = "p1", title = "Launch")
        viewModel.open("p1")
        viewModel.addTask()
        assertTrue(viewModel.state.value.error!!.contains("Task title"))

        viewModel.setTaskTitle("Write spec")
        viewModel.setTaskKind("agent")
        viewModel.addTask()
        assertEquals("Write spec", repository.lastTaskTitle)
        assertEquals("agent", repository.lastTaskKind)
        assertEquals(1, viewModel.state.value.selected?.tasks?.size)
    }

    @Test
    fun `task actions call the repository`() {
        viewModel.open("p1")
        viewModel.approveTask("t1")
        viewModel.retryTask("t1")
        viewModel.completeTask("t1")
        assertEquals(listOf("approve:t1", "retry:t1", "complete:t1"), repository.taskActions)
    }

    @Test
    fun `project controls map to status changes`() {
        viewModel.open("p1")
        viewModel.pause()
        assertEquals("paused", repository.detail.status)
        viewModel.resume()
        assertEquals("active", repository.detail.status)
        viewModel.requestCancel()
        assertTrue(viewModel.state.value.confirmCancel)
        viewModel.cancel()
        assertEquals("cancelled", repository.detail.status)
        assertEquals(false, viewModel.state.value.confirmCancel)
    }

    @Test
    fun `verification uses the written note`() {
        viewModel.open("p1")
        viewModel.setNote("Ran the full suite")
        viewModel.verify()
        assertEquals("Ran the full suite", repository.lastNote)
        assertEquals("completed", viewModel.state.value.selected?.status)
    }

    @Test
    fun `error is surfaced and retry recovers`() {
        repository.listResult = AppResult.Failure("offline")
        viewModel.load()
        assertEquals("offline", viewModel.state.value.error)

        repository.listResult = null
        repository.projects = mutableListOf(Project(id = "p1", title = "Launch"))
        viewModel.load()
        assertNull(viewModel.state.value.error)
        assertEquals(1, viewModel.state.value.projects.size)
    }
}

private class FakeProjectsRepository : ProjectsRepository {
    var projects = mutableListOf<Project>()
    var detail = Project(id = "p1", title = "Launch", summary = ProjectSummary())
    var listResult: AppResult<List<Project>>? = null
    var lastCreatedTitle: String? = null
    var lastTaskTitle: String? = null
    var lastTaskKind: String? = null
    var lastNote: String? = null
    val taskActions = mutableListOf<String>()

    override suspend fun list(): AppResult<List<Project>> =
        listResult ?: AppResult.Success(projects.toList())

    override suspend fun get(id: String): AppResult<Project> = AppResult.Success(detail)

    override suspend fun create(
        title: String,
        goal: String,
        criteria: String,
    ): AppResult<Project> {
        lastCreatedTitle = title
        val project = Project(id = "new", title = title, goal = goal, completionCriteria = criteria)
        projects.add(project)
        return AppResult.Success(project)
    }

    override suspend fun addTask(
        projectId: String,
        title: String,
        kind: String,
    ): AppResult<Project> {
        lastTaskTitle = title
        lastTaskKind = kind
        detail = detail.copy(tasks = detail.tasks + ProjectTask(id = "t1", title = title, kind = kind))
        return AppResult.Success(detail)
    }

    override suspend fun approveTask(projectId: String, taskId: String): AppResult<Project> {
        taskActions.add("approve:$taskId")
        return AppResult.Success(detail)
    }

    override suspend fun completeTask(
        projectId: String,
        taskId: String,
        note: String,
    ): AppResult<Project> {
        taskActions.add("complete:$taskId")
        lastNote = note
        return AppResult.Success(detail)
    }

    override suspend fun retryTask(projectId: String, taskId: String): AppResult<Project> {
        taskActions.add("retry:$taskId")
        return AppResult.Success(detail)
    }

    override suspend fun pause(id: String): AppResult<Project> {
        detail = detail.copy(status = "paused")
        return AppResult.Success(detail)
    }

    override suspend fun resume(id: String): AppResult<Project> {
        detail = detail.copy(status = "active")
        return AppResult.Success(detail)
    }

    override suspend fun cancel(id: String): AppResult<Project> {
        detail = detail.copy(status = "cancelled")
        return AppResult.Success(detail)
    }

    override suspend fun verify(id: String, note: String): AppResult<Project> {
        lastNote = note
        detail = detail.copy(status = "completed", verificationNote = note)
        return AppResult.Success(detail)
    }

    override suspend fun addNote(id: String, detail: String): AppResult<Project> {
        lastNote = detail
        return AppResult.Success(this.detail)
    }
}
