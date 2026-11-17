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
        store.activate("alice")
        invalid.forEach { args -> assertEquals(args.toString(), JsonPrimitive("error"), store.tool(args.jsonObject)["status"]); assertEquals(0, store.progress.index); assertTrue(store.progress.services.isEmpty()) }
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
        store.choose("next"); assertEquals("screen", store.stepId)
        assertEquals(JsonPrimitive("requires_tap"), store.choose("prepare")["status"])
        assertEquals(JsonPrimitive(false), ready["screenReady"])
        store.choose("skip"); assertEquals("done", store.stepId); store.choose("next"); assertFalse(store.progress.active)
        store.activate("alice"); assertFalse(store.progress.active); assertEquals(listOf("gmail", "docs"), store.progress.services)
        store.activate("bob"); assertTrue(store.progress.active); assertTrue(store.progress.services.isEmpty())
        store.activate("alice"); store.restart(); assertEquals("google", store.stepId)
        store.choose("skip"); store.choose("back"); assertEquals("google", store.stepId)
        store.choose("dismiss"); assertEquals(JsonPrimitive("error"), store.choose("skip")["status"])
        store.activate(null); assertEquals(JsonPrimitive("error"), store.restart()["status"])
    }

    @Test fun storageFailureNeverBlocksAssistantOrSetup() {
        val store = SetupStore(definition, { "corrupt json" }, { _, _ -> false }, { buildJsonObject {} })
        store.activate("alice"); store.choose("skip")
        assertEquals("notifications", store.stepId); assertTrue(store.progress.error.contains("Device storage"))
    }
}
