package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test

class DeviceCommandModelTest {
    private fun command(status: String, action: String = "show_card", online: Boolean = true, message: String = "") = buildJsonObject {
        put("status", status); put("action", action); put("message", message)
        put("target", buildJsonObject { put("displayName", "Mac (Studio)"); put("online", online) })
    }
    @Test fun sharedSettingsLoad() {
        assertEquals("use_device", DeviceCommandModel.name)
        assertEquals(listOf("devices", "send", "status"), DeviceCommandModel.operations)
        assertEquals(listOf("show_card", "open_url"), DeviceCommandModel.actions)
        assertEquals(4000L, DeviceCommandModel.foregroundPollMillis); assertEquals(10_000L, DeviceCommandModel.backgroundPollMillis)
        assertTrue("needs_tap" !in DeviceCommandModel.terminal && "done" in DeviceCommandModel.terminal)
    }
    @Test fun outcomeWordingMatchesTheOtherClients() {
        assertEquals("Shown on Mac (Studio).", DeviceCommandModel.outcome(command("done")))
        assertEquals("Opened in Chrome on Mac (Studio).", DeviceCommandModel.outcome(command("done", "open_url")))
        assertEquals("Waiting for you to tap Open on Mac (Studio).", DeviceCommandModel.outcome(command("needs_tap", "open_url")))
        assertEquals("Mac (Studio) isn’t open right now. It will show this if Orbit opens there within 5 minutes.", DeviceCommandModel.outcome(command("queued", online = false)))
        assertEquals("Sent to Mac (Studio). Waiting for it to pick this up.", DeviceCommandModel.outcome(command("queued")))
        assertEquals("Mac (Studio) couldn’t do it: Chrome is not installed", DeviceCommandModel.outcome(command("failed", message = "Chrome is not installed")))
        assertEquals("Mac (Studio) didn’t pick this up in time. Nothing happened there.", DeviceCommandModel.outcome(command("expired")))
        assertEquals("Dismissed on Mac (Studio).", DeviceCommandModel.outcome(command("declined")))
    }
    @Test fun theAssistantCannotUseUnknownFieldsOrOperations() {
        DeviceCommandModel.checkArgs(setOf("operation", "device", "action", "kind", "title"), "send")
        assertThrows(IllegalArgumentException::class.java) { DeviceCommandModel.checkArgs(setOf("operation"), "approve") }
        assertThrows(IllegalArgumentException::class.java) { DeviceCommandModel.checkArgs(setOf("operation", "tap"), "send") }
    }
    @Test fun remoteCardsKeepOnlyCardFields() {
        val args = buildJsonObject { put("kind", "note"); put("title", "Hi"); put("body", "b"); put("url", "https://example.com"); put("extra", 1) }
        val card = DeviceCommandModel.cardArgs(args)
        assertEquals(setOf("kind", "title", "body"), card.keys)
    }
}
