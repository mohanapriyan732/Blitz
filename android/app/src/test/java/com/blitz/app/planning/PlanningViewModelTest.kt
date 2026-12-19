package com.blitz.app.planning

import com.blitz.app.core.AppResult
import com.blitz.app.data.model.Page
import com.blitz.app.data.model.PlanClarifyRequest
import com.blitz.app.data.model.PlanDraft
import com.blitz.app.data.model.PlanExecution
import com.blitz.app.data.model.PlanPreview
import com.blitz.app.data.model.PlanPreviewRequest
import com.blitz.app.data.model.PlanStep
import com.blitz.app.data.model.WorkflowExecution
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
class PlanningViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repository = FakePlanningRepository()
    private lateinit var viewModel: PlanningViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(dispatcher)
        viewModel = PlanningViewModel(repository, dispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun draft(
        status: String = "ready",
        questions: List<String> = emptyList(),
    ) = PlanDraft(
        id = "p1",
        status = status,
        request = "plan it",
        plan = PlanPreview(
            feasible = true,
            goal = "Do the thing",
            steps = listOf(PlanStep(1, "system.get_current_time")),
            riskLevel = "low",
            needsClarification = questions.isNotEmpty(),
            questions = questions,
        ),
        questions = questions,
    )

    @Test
    fun `preview stores the draft and sizes answers to questions`() {
        repository.previewResult = AppResult.Success(draft(questions = listOf("When?")))
        viewModel.setRequest("  plan it  ")
        viewModel.preview()
        assertEquals("plan it", repository.lastInstruction)
        assertEquals("p1", viewModel.state.value.draft?.id)
        assertEquals(listOf(""), viewModel.state.value.answers)
        assertTrue(!viewModel.state.value.isLoading)
    }

    @Test
    fun `clarification submits answers and updates the draft`() {
        repository.previewResult = AppResult.Success(
            draft(status = "needs_clarification", questions = listOf("When?"))
        )
        viewModel.preview()
        viewModel.setAnswer(0, "tomorrow")
        repository.clarifyResult = AppResult.Success(draft())
        viewModel.clarify()
        assertEquals(listOf("tomorrow"), repository.lastAnswers)
        assertEquals("ready", viewModel.state.value.draft?.status)
        assertEquals(emptyList<String>(), viewModel.state.value.answers)
    }

    @Test
    fun `execute reports the execution state`() {
        repository.previewResult = AppResult.Success(draft())
        viewModel.preview()
        repository.executeResult = AppResult.Success(
            PlanExecution(
                workflowId = "w1",
                execution = WorkflowExecution(id = "e1", workflowId = "w1", status = "pending"),
            )
        )
        viewModel.execute()
        assertEquals("executed", viewModel.state.value.draft?.status)
        assertTrue(viewModel.state.value.status!!.contains("pending"))
    }

    @Test
    fun `discard clears the draft`() {
        repository.previewResult = AppResult.Success(draft())
        viewModel.preview()
        viewModel.discard()
        assertNull(viewModel.state.value.draft)
        assertEquals("Plan discarded.", viewModel.state.value.status)
    }

    @Test
    fun `error is surfaced and retry recovers`() {
        repository.previewResult = AppResult.Failure("offline")
        viewModel.setRequest("plan it")
        viewModel.preview()
        assertEquals("offline", viewModel.state.value.error)

        repository.previewResult = AppResult.Success(draft())
        viewModel.preview()
        assertNull(viewModel.state.value.error)
        assertEquals("p1", viewModel.state.value.draft?.id)
    }

    @Test
    fun `out of range answers are ignored`() {
        repository.previewResult = AppResult.Success(draft(questions = listOf("When?")))
        viewModel.preview()
        viewModel.setAnswer(5, "ignored")
        assertEquals(listOf(""), viewModel.state.value.answers)
    }
}

private class FakePlanningRepository : PlanningRepository {
    var previewResult: AppResult<PlanDraft> = AppResult.Failure("not set")
    var clarifyResult: AppResult<PlanDraft> = AppResult.Failure("not set")
    var executeResult: AppResult<PlanExecution> = AppResult.Failure("not set")
    var lastInstruction = ""
    var lastAnswers: List<String> = emptyList()

    override suspend fun preview(instruction: String): AppResult<PlanDraft> {
        lastInstruction = instruction
        return previewResult
    }

    override suspend fun clarify(id: String, answers: List<String>): AppResult<PlanDraft> {
        lastAnswers = answers
        return clarifyResult
    }

    override suspend fun execute(id: String): AppResult<PlanExecution> = executeResult

    override suspend fun discard(id: String): AppResult<Unit> = AppResult.Success(Unit)

    override suspend fun get(id: String): AppResult<PlanDraft> = previewResult

    override suspend fun list(limit: Int, offset: Int): AppResult<Page<PlanDraft>> =
        AppResult.Success(Page())
}
