package com.blitz.app.agentactivity

import com.blitz.app.data.model.AppNotification
import com.blitz.app.data.model.Approval
import com.blitz.app.data.model.Workflow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentActivityMapperTest {
    private fun workflow(id: String, status: String, title: String = "Run") =
        Workflow(id = id, title = title, status = status)

    private fun approval(id: String, summary: String) = Approval(
        id = id,
        workflowId = "w",
        workflowExecutionId = "e",
        workflowStepId = "s",
        toolId = "email.send",
        toolVersion = "1.0.0",
        argumentHash = "hash",
        actionSummary = summary,
        status = "pending",
        expiresAt = "",
        createdAt = "",
    )

    private fun notification(id: String, type: String, title: String, body: String) =
        AppNotification(
            id = id,
            type = type,
            title = title,
            body = body,
            createdAt = "",
        )

    @Test
    fun `workflow statuses map to terminal kinds`() {
        val mapped = AgentActivityMapper.fromWorkflows(
            listOf(
                workflow("1", "failed"),
                workflow("2", "running"),
                workflow("3", "completed"),
                workflow("4", "waiting_approval"),
            )
        ).associateBy { it.id }
        assertEquals(AgentEventKind.ERROR, mapped["workflow:1:failed"]?.kind)
        assertEquals(AgentEventKind.ACTIVE, mapped["workflow:2:running"]?.kind)
        assertEquals(AgentEventKind.INFO, mapped["workflow:3:completed"]?.kind)
        assertEquals(AgentEventKind.APPROVAL, mapped["workflow:4:waiting_approval"]?.kind)
    }

    @Test
    fun `approvals are actionable rows`() {
        val row = AgentActivityMapper.fromApprovals(listOf(approval("a1", "Send the report"))).single()
        assertEquals(AgentEventKind.APPROVAL, row.kind)
        assertEquals("Send the report", row.detail)
    }

    @Test
    fun `notification bodies are never included`() {
        val row = AgentActivityMapper.fromNotifications(
            listOf(
                notification(
                    "n1",
                    "workflow_failed",
                    "Workflow failed",
                    "secret body content",
                )
            )
        ).single()
        assertEquals(AgentEventKind.ERROR, row.kind)
        assertFalse(row.detail.contains("secret body content"))
        assertFalse(row.title.contains("secret body content"))
    }

    @Test
    fun `credentials in text are redacted and truncated`() {
        val redacted = AgentActivityMapper.redact(
            "Authorization: Bearer abc.def.ghi and sk-1234567890abcdef plus " + "x".repeat(400)
        )
        assertFalse(redacted.contains("abc.def.ghi"))
        assertFalse(redacted.contains("sk-1234567890abcdef"))
        assertTrue(redacted.length <= 120)
    }

    @Test
    fun `merge deduplicates and bounds`() {
        val first = AgentActivityMapper.fromApprovals(listOf(approval("a1", "one")))
        val duplicate = AgentActivityMapper.fromApprovals(listOf(approval("a1", "one")))
        val many = AgentActivityMapper.fromWorkflows(
            (1..10).map { workflow(it.toString(), "completed") }
        )
        val merged = AgentActivityMapper.merge(first, duplicate, many, limit = 5)
        assertEquals(5, merged.size)
        assertEquals(merged.map { it.id }.distinct().size, merged.size)
        assertTrue(merged.first().id.startsWith("approval:"))
    }

    @Test
    fun `empty sources produce no fabricated rows`() {
        assertTrue(AgentActivityMapper.merge().isEmpty())
    }
}
