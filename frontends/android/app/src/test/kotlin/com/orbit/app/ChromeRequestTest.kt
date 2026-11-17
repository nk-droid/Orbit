package com.orbit.app

import kotlinx.serialization.json.*
import java.io.File
import org.junit.Assert.*
import org.junit.Test

class ChromeRequestTest {
    @Test fun sharedRequestSafetyAndPlatformLimits() {
        val fixture = Json.parseToJsonElement(File(requireNotNull(System.getProperty("orbit.browserFixtures"))).readText()).jsonObject
        fun args(item: JsonElement): Map<String, Any?> = item.jsonObject.mapValues { (_, value) -> if (value.jsonPrimitive.isString) value.jsonPrimitive.content else value.jsonPrimitive.booleanOrNull }
        fixture.getValue("valid").jsonArray.forEach { ChromeRequest.parse(args(it)) }
        (fixture.getValue("invalid").jsonArray + fixture.getValue("desktopOnly").jsonArray).forEach {
            assertThrows(it.toString(), Exception::class.java) { ChromeRequest.parse(args(it)) }
        }
    }
    @Test fun newTabTargetsAndNormalDefault() {
        assertEquals("https://www.google.com/", ChromeRequest.parse(mapOf("action" to "new_tab")).destination)
        assertEquals("https://example.com", ChromeRequest.parse(mapOf("action" to "new_tab", "url" to "example.com", "mode" to "default")).destination)
        assertNull(ChromeRequest.parse(mapOf("action" to "open")).destination)
    }
}
