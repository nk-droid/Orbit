package com.orbit.app

import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import kotlin.random.Random

class BrowserSessionContractTest {
    private val contract = Json.parseToJsonElement(File(System.getProperty("orbit.browserContract")).readText()).jsonObject
    private fun step(name: String) = contract.getValue("steps").jsonArray.map { it.jsonObject }.first { it.getValue("name").jsonPrimitive.content == name }.getValue("response").jsonObject

    @Test fun replaysRecordedBackendStates() {
        val pending = step("current_with_pending")
        assertTrue(BrowserSessionModel.needsFastPolling(pending))
        val action = BrowserSessionModel.pending(pending).single()
        assertEquals("Click button \"Add to basket\"", BrowserSessionModel.describe(action))
        assertEquals("https://shop.example", BrowserSessionModel.text(action, "origin"))
        assertEquals("Needs your approval", BrowserSessionModel.label(BrowserSessionModel.text(action, "status")))
        assertTrue(BrowserSessionModel.text(BrowserSessionModel.session(pending)!!, "screenshot")!!.startsWith("data:image/jpeg;base64,"))
        val after = step("current_after")
        assertFalse(BrowserSessionModel.needsFastPolling(after))
        assertEquals("Done", BrowserSessionModel.label(BrowserSessionModel.text(BrowserSessionModel.actions(after).first(), "status")))
        assertNull(BrowserSessionModel.session(step("current_closed"))?.let { BrowserSessionModel.text(it, "id") })
        assertEquals("approval_required", BrowserSessionModel.text(step("approval_required"), "status"))
        assertEquals("sensitive_field", BrowserSessionModel.text(step("sensitive_field"), "status"))
        assertEquals("url_blocked", BrowserSessionModel.text(step("url_blocked"), "status"))
    }

    @Test fun replaysDialogScrollHoverAndScreenshotStates() {
        val open = step("dialog_open")
        assertEquals("dialog_open", BrowserSessionModel.text(open, "status"))
        val dialog = BrowserSessionModel.pending(step("current_with_dialog")).single()
        assertEquals("dialog", BrowserSessionModel.text(dialog, "tool"))
        assertEquals("The page asks: \"Delete this list? This can't be undone.\"", BrowserSessionModel.describe(dialog))
        assertEquals("rejected", BrowserSessionModel.text(step("dialog_dismissed").getValue("action").jsonObject, "status"))
        assertEquals("bottom", BrowserSessionModel.text(step("scroll").getValue("scroll").jsonObject, "direction"))
        assertEquals("ok", BrowserSessionModel.text(step("hover"), "status"))
        assertEquals("permission_required", BrowserSessionModel.text(step("screenshot_permission_required"), "status"))
        assertEquals(true, BrowserSessionModel.session(step("current_screenshot_requested"))!!["screenshotRequested"]?.jsonPrimitive?.booleanOrNull)
        assertEquals(true, BrowserSessionModel.session(step("screenshots_allowed"))!!["modelScreenshots"]?.jsonPrimitive?.booleanOrNull)
        assertEquals("image/jpeg", BrowserSessionModel.text(step("screenshot").getValue("modelImage").jsonObject, "mimeType"))
        assertTrue(BrowserSessionModel.scrollDirections.containsAll(listOf("down", "up", "top", "bottom")))
    }

    @Test fun modelCannotReachApprovalOrUnknownOperations() {
        for (bad in listOf("""{"operation":"approve","actionId":"x"}""", """{"operation":"click","digest":"${"f".repeat(64)}"}""", """{"operation":"evaluate"}""", """{"operation":"grant","origin":"https://a.example"}"""))
            assertThrows(IllegalArgumentException::class.java) { BrowserSessionModel.requestBody(Json.parseToJsonElement(bad).jsonObject, "id") }
        val body = BrowserSessionModel.requestBody(Json.parseToJsonElement("""{"operation":"click","ref":"e3","element":"Add","url":""}""").jsonObject, "op-1")
        assertEquals(setOf("operationId", "operation", "ref", "element"), body.keys)
    }

    @Test fun onlyWebPagesCanBeHandedToChrome() {
        assertEquals("https://shop.example/", BrowserSessionModel.safeWebUrl("https://shop.example/"))
        for (bad in listOf("javascript:alert(1)", "file:///etc/hosts", "https://user:pass@example.org/", "", "intent://x#Intent;end")) assertNull(BrowserSessionModel.safeWebUrl(bad))
    }

    /** Seeded random property: a request body is built iff every key is allowed and the operation is known. */
    @Test fun requestBodyAcceptsExactlyAllowedShapes() {
        val random = Random(20261119)
        val keys = BrowserSessionModel.modelFields + listOf("digest", "actionId", "origin", "approve", "function", "filename")
        val operations = BrowserSessionModel.operations.toList() + listOf("approve", "evaluate", "run_code", "")
        repeat(500) {
            val chosen = keys.shuffled(random).take(random.nextInt(1, 5)).toSet() + "operation"
            val operation = operations.random(random)
            val args = buildJsonObject { chosen.forEach { key -> if (key == "operation") put(key, operation) else put(key, "v${random.nextInt(9)}") } }
            val valid = chosen.all { it in BrowserSessionModel.modelFields } && operation in BrowserSessionModel.operations
            val result = runCatching { BrowserSessionModel.requestBody(args, "op") }
            assertEquals("$args", valid, result.isSuccess)
            result.getOrNull()?.let { assertTrue(it.keys.all { key -> key == "operationId" || key in BrowserSessionModel.modelFields }) }
        }
    }
}
