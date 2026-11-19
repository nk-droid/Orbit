package com.orbit.app

import java.io.File
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test

class SetupStoreTest {
    private val definition = Json.parseToJsonElement(File(requireNotNull(System.getProperty("orbit.setupDefinition"))).readText()).jsonObject
    private val invalid = Json.parseToJsonElement(File(requireNotNull(System.getProperty("orbit.setupFixtures"))).readText()).jsonObject.getValue("invalidGoogle").jsonArray

    @Test fun sharedValidationAndActualReadiness() {
        val disk = mutableMapOf<String, String>()
        var ready = Json.parseToJsonElement("""{"googleConfigured":false,"googleConnections":0,"googleServices":[],"notificationsEnabled":false,"voiceEnabled":false,"screenReady":false}""").jsonObject
        val store = SetupStore(definition, disk::get, { key, value -> disk[key] = value; true }, { ready })
        store.activate("alice"); assertEquals("welcome", store.stepId); store.choose("next")
        invalid.forEach { args -> assertEquals(args.toString(), JsonPrimitive("error"), store.tool(args.jsonObject)["status"]); assertEquals("google", store.stepId); assertTrue(store.progress.services.isEmpty()) }
        assertEquals(JsonPrimitive("error"), store.choose("next")["status"])
        store.tool(Json.parseToJsonElement("""{"action":"services","step":"google","services":["gmail","docs"]}""").jsonObject)
        assertEquals(JsonPrimitive("error"), store.choose("prepare")["status"])
        ready = JsonObject(ready + ("googleConfigured" to JsonPrimitive(true)))
        val prepared = store.choose("prepare")
        assertEquals(JsonPrimitive("requires_tap"), prepared["status"])
        assertEquals(JsonPrimitive(false), prepared["permissionGrantedByTool"])
        assertEquals(JsonPrimitive(false), prepared["externalActionExecuted"])
        ready = JsonObject(ready + mapOf("googleConnections" to JsonPrimitive(1), "googleServices" to JsonArray(listOf(JsonPrimitive("gmail")))))
        assertEquals(JsonPrimitive("error"), store.choose("next")["status"])
        ready = JsonObject(ready + ("googleServices" to JsonArray(listOf(JsonPrimitive("gmail"), JsonPrimitive("docs")))))
        store.choose("next"); assertEquals("notifications", store.stepId)
        assertEquals(JsonPrimitive("error"), store.choose("next")["status"])
        assertEquals(JsonPrimitive("requires_tap"), store.choose("prepare")["status"])
        assertEquals(JsonPrimitive(false), ready["notificationsEnabled"])
        ready = JsonObject(ready + ("notificationsEnabled" to JsonPrimitive(true)))
        store.choose("next"); assertEquals("voice", store.stepId)
        assertEquals(JsonPrimitive("error"), store.choose("next")["status"])
        ready = JsonObject(ready + ("voiceEnabled" to JsonPrimitive(true)))
        store.choose("next"); assertEquals("browser", store.stepId); store.choose("next"); assertEquals("screen", store.stepId)
        assertEquals(JsonPrimitive("requires_tap"), store.choose("prepare")["status"])
        assertEquals(JsonPrimitive(false), ready["screenReady"])
        store.choose("skip"); assertEquals("location", store.stepId); store.choose("skip"); assertEquals("done", store.stepId); store.choose("next"); assertFalse(store.progress.active)
        store.activate("alice"); assertFalse(store.progress.active); assertEquals(listOf("gmail", "docs"), store.progress.services)
        store.activate("bob"); assertTrue(store.progress.active); assertTrue(store.progress.services.isEmpty())
        store.activate("alice"); store.restart(); assertEquals("welcome", store.stepId); store.choose("next")
        store.choose("skip"); store.choose("back"); assertEquals("google", store.stepId)
        store.choose("dismiss"); assertEquals(JsonPrimitive("error"), store.choose("skip")["status"])
        store.activate(null); assertEquals(JsonPrimitive("error"), store.restart()["status"])
    }

    @Test fun storageFailureNeverBlocksAssistantOrSetup() {
        val store = SetupStore(definition, { "corrupt json" }, { _, _ -> false }, { buildJsonObject {} })
        store.activate("alice"); store.choose("skip")
        assertEquals("google", store.stepId); assertTrue(store.progress.error.contains("Device storage"))
    }

    @Test fun commandsAskForDetailsAndPreserveLegacyCompletion() {
        val disk = mutableMapOf("v1:legacy" to """{"version":1,"active":false,"index":4,"services":["gmail"]}""", "v1:unfinished" to """{"version":1,"active":true,"index":2,"services":[]}""")
        val store = SetupStore(definition, disk::get, { key, value -> disk[key] = value; true }, { buildJsonObject { put("googleConfigured", true) } })
        store.activate("legacy"); assertFalse(store.progress.active); assertEquals("done", store.stepId)
        store.activate("unfinished"); assertEquals("voice", store.stepId)
        store.activate("new")
        val missing = store.tool(Json.parseToJsonElement("""{"action":"connect","step":"welcome"}""").jsonObject)
        assertEquals(JsonPrimitive("needs_details"), missing["status"]); assertEquals("google", store.stepId)
        val connect = store.tool(Json.parseToJsonElement("""{"action":"connect","step":"google","services":["calendar"]}""").jsonObject)
        assertEquals(JsonPrimitive("connect_requested"), connect["status"]); assertEquals(listOf("calendar"), store.progress.services)
        assertEquals(JsonPrimitive(false), connect["permissionGrantedByTool"])
        store.tool(Json.parseToJsonElement("""{"action":"navigate","step":"google","target":"browser"}""").jsonObject)
        assertEquals("browser", store.stepId)
        store.activate("new"); assertEquals("browser", store.stepId)
        assertEquals(JsonPrimitive("error"), store.tool(Json.parseToJsonElement("""{"action":"navigate","step":"browser","target":"slack"}""").jsonObject)["status"])
    }
}
