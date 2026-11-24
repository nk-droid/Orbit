package com.orbit.app

import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import java.io.File

class HybridTaskTest {
    @Before fun settings() { HybridTaskModel.settings = Json.parseToJsonElement(File(System.getProperty("orbit.hybridTasks")).readText()).jsonObject }

    /** Every shared routing vector gives the same route as web and macOS (requirement 8.2). */
    @Test fun replaysSharedRoutingVectors() {
        val fixture = Json.parseToJsonElement(File(System.getProperty("orbit.hybridRouting")).readText()).jsonObject
        for (vector in fixture.getValue("vectors").jsonArray.map { it.jsonObject }) {
            fun s(key: String) = vector.getValue(key).jsonPrimitive.content
            val route = HybridTaskModel.route(s("task"), s("platform"), vector.getValue("localReady").jsonPrimitive.boolean, vector.getValue("chars").jsonPrimitive.int, vector.getValue("fallback").jsonPrimitive.boolean)
            assertEquals(s("name"), s("route"), route)
        }
    }

    /** Android has no local text model in this release (D1): every task goes to the cloud, and offline capture is refused (H12). */
    @Test fun androidRoutesLocallyOnlyWithGeminiNano() {
        for (task in HybridTaskModel.settings.getValue("tasks").jsonObject.keys) {
            val withNano = HybridTaskModel.route(task, "android", localReady = true, chars = 10, fallback = true)
            val without = HybridTaskModel.route(task, "android", localReady = false, chars = 10, fallback = true)
            if (task == "offline_reminder") { assertEquals("refuse", withNano); continue }
            assertEquals(task, "local", withNano); assertNotEquals(task, "local", without)
        }
        assertEquals("refuse", HybridTaskModel.route("card_summary", "android", localReady = false, chars = 10, fallback = false))
    }

    @Test fun outputChecksMatchTheOtherClients() {
        assertEquals("Weekly Groceries", HybridTaskModel.check("workflow_title", "```json\n{\"name\":\"Weekly Groceries\",\"description\":\"x\"}\n```")!!.jsonObject["name"]!!.jsonPrimitive.content)
        assertNull(HybridTaskModel.check("workflow_title", "Sure!"))
        assertNull(HybridTaskModel.check("memory_learning", "{\"facts\":[]}") { it.jsonObject["operations"] is JsonArray })
        assertEquals("Sam wants Sunday.", HybridTaskModel.check("card_summary", "  “Sam wants Sunday.”  ")!!.jsonPrimitive.content)
        assertNull(HybridTaskModel.check("card_summary", "   "))
        assertEquals(80, HybridTaskModel.check("continue_title", "a".repeat(200))!!.jsonPrimitive.content.length)
        assertTrue(HybridTaskModel.framed("x").contains("BEGIN DATA\nx\nEND DATA"))
    }

    /** Draft rewrites become new reviews through the existing intents; anything else can't be rewritten (H8). */
    @Test fun rewriteTargets() {
        val email = Json.parseToJsonElement("""{"service":"gmail","tool":"gmail.send","status":"pending","preview":{"emailPreview":{}},"arguments":{"to":["sam@example.com"],"cc":[],"subject":"Hike","body":"Hi Sam","replyToMessageId":null}}""").jsonObject
        val target = GoogleModel.rewriteTarget(email)!!
        assertEquals("mail.send", target.intent); assertEquals("Hi Sam", target.text)
        assertEquals(Json.parseToJsonElement("""{"to":["sam@example.com"],"subject":"Hike","body":"Sunday?"}"""), target.params("Sunday?"))
        val chat = Json.parseToJsonElement("""{"service":"chat","tool":"send_message","status":"pending","preview":{"chatPreview":{}},"arguments":{"conversationId":"spaces/AAA","messageText":"Ship it","threadId":"spaces/AAA/threads/1"}}""").jsonObject
        assertEquals(Json.parseToJsonElement("""{"conversationId":"spaces/AAA","text":"Ship it today","threadId":"spaces/AAA/threads/1"}"""), GoogleModel.rewriteTarget(chat)!!.params("Ship it today"))
        assertNull(GoogleModel.rewriteTarget(JsonObject(email + ("tool" to JsonPrimitive("calendar.create")))))
    }
    @Test fun localRequestsPreferTheDeviceAndUseTheCloudOnlyWhenAllowed() {
        assertEquals("only_in_cloud", HybridTaskModel.mode("cloud", cloudAllowed = true))
        assertEquals("prefer_on_device", HybridTaskModel.mode("local", cloudAllowed = true))
        assertEquals("only_on_device", HybridTaskModel.mode("local", cloudAllowed = false))
    }
    @OptIn(com.google.firebase.ai.type.PublicPreviewAPI::class)
    @Test fun geminiNanoStatusLabelsAndAndroidIsALocalPlatform() {
        assertEquals("available", GeminiNano.label(com.google.firebase.ai.OnDeviceModelStatus.AVAILABLE))
        assertEquals("downloadable", GeminiNano.label(com.google.firebase.ai.OnDeviceModelStatus.DOWNLOADABLE))
        assertEquals("unavailable", GeminiNano.label(com.google.firebase.ai.OnDeviceModelStatus.UNAVAILABLE))
        // A phone without Gemini Nano (for example a Galaxy S23 FE) never routes locally; with it, short input does.
        assertEquals("cloud", HybridTaskModel.route("card_summary", "android", localReady = false, chars = 100, fallback = true))
        assertEquals("local", HybridTaskModel.route("card_summary", "android", localReady = true, chars = 100, fallback = true))
        assertEquals("refuse", HybridTaskModel.route("offline_reminder", "android", localReady = true, chars = 40, fallback = true))
    }
}

