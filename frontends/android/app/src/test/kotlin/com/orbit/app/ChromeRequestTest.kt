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
    @Test fun navigateReusesOrbitTabAndOthersCreateOne() {
        val nav = ChromeRequest.tabExtras("navigate", "com.orbit.app")
        assertEquals("com.orbit.app", nav["com.android.browser.application_id"])
        assertEquals(false, nav["create_new_tab"])
        listOf("open", "search", "new_tab").forEach {
            val extras = ChromeRequest.tabExtras(it, "com.orbit.app")
            assertEquals("com.orbit.app", extras["com.android.browser.application_id"])
            assertEquals(true, extras["create_new_tab"])
        }
        assertEquals("https://www.amazon.in/s?k=iphone+18", ChromeRequest.parse(mapOf("action" to "navigate", "url" to "https://www.amazon.in/s?k=iphone+18")).destination)
    }
}
