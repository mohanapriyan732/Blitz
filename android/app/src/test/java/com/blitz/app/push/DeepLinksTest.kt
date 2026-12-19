package com.blitz.app.push

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class DeepLinksTest {
    private val id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"

    @Test
    fun `supported links parse`() {
        assertEquals(
            DeepLinkTarget.Notification(id),
            DeepLinks.parse("blitz://notification/$id"),
        )
        assertEquals(
            DeepLinkTarget.Approval(id),
            DeepLinks.parse("blitz://approval/$id"),
        )
        assertEquals(
            DeepLinkTarget.Workflow(id),
            DeepLinks.parse("blitz://workflow/$id"),
        )
        assertEquals(
            DeepLinkTarget.NotificationCentre,
            DeepLinks.parse("blitz://notifications"),
        )
        assertEquals(
            DeepLinkTarget.Integrations,
            DeepLinks.parse("blitz://integrations"),
        )
    }

    @Test
    fun `uri round trips`() {
        listOf(
            DeepLinkTarget.Notification(id),
            DeepLinkTarget.Approval(id),
            DeepLinkTarget.Workflow(id),
            DeepLinkTarget.NotificationCentre,
            DeepLinkTarget.Integrations,
        ).forEach { target ->
            assertEquals(target, DeepLinks.parse(DeepLinks.uri(target)))
        }
    }

    @Test
    fun `foreign or malformed links are rejected`() {
        assertNull(DeepLinks.parse(null))
        assertNull(DeepLinks.parse(""))
        assertNull(DeepLinks.parse("not a uri"))
        assertNull(DeepLinks.parse("https://notification/$id"))
        assertNull(DeepLinks.parse("blitz://unknown/$id"))
        assertNull(DeepLinks.parse("blitz://notification"))
        assertNull(DeepLinks.parse("blitz://notification/not-a-uuid"))
        assertNull(DeepLinks.parse("blitz://notification/$id/extra"))
        assertNull(DeepLinks.parse("blitz://notifications/extra"))
    }
}
