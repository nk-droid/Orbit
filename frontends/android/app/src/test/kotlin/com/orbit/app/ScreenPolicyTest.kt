package com.orbit.app

import kotlinx.serialization.json.*
import java.io.File
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.*
import org.junit.Test

class ScreenPolicyTest {
    @Test fun sharedConsentAndRequestVectors() {
        val fixtures = Json.parseToJsonElement(File(requireNotNull(System.getProperty("orbit.screenFixtures"))).readText()).jsonObject
        fun args(value: JsonElement): Map<String, Any?> = value.jsonObject.mapValues { (_, item) -> if (item.jsonPrimitive.isString) item.jsonPrimitive.content else item.jsonPrimitive.booleanOrNull ?: item.jsonPrimitive.intOrNull }
        fixtures.getValue("valid").jsonArray.forEach { ScreenPolicy.request(args(it)) }
        fixtures.getValue("invalid").jsonArray.forEach { assertThrows(Exception::class.java) { ScreenPolicy.request(args(it)) } }
        val consent = ScreenConsent("current", "user-a", "snapshot", 60_000)
        fixtures.getValue("consents").jsonArray.forEach {
            val row = it.jsonObject
            assertEquals(row.getValue("valid").jsonPrimitive.boolean, consent.valid(row.getValue("id").jsonPrimitive.content, row.getValue("owner").jsonPrimitive.content, row.getValue("now").jsonPrimitive.long))
        }
    }
    @Test fun sharedIntentVectors() {
        val fixtures = Json.parseToJsonElement(File(requireNotNull(System.getProperty("orbit.screenFixtures"))).readText()).jsonObject
        val rows = fixtures.getValue("intents").jsonArray
        assertTrue(rows.size >= 15)
        rows.forEach { row ->
            val vector = row.jsonObject; val expected = vector.getValue("intent").let { if (it is JsonNull) null else it.jsonPrimitive.content }
            assertEquals(vector.getValue("text").jsonPrimitive.content, expected, ScreenPolicy.intent(vector.getValue("text").jsonPrimitive.content))
        }
        assertEquals("stream", ScreenPolicy.intent("Watch my screen. Don't stop me."))
        assertEquals("stream", ScreenPolicy.intent("share my screen live"))
        assertNull(ScreenPolicy.intent("")); assertNull(ScreenPolicy.intent("screen"))
    }
    @Test fun sourceSessionIsReusableUntilRevokedAndBoundToAccount() {
        val source = ScreenGrant("source-one", "user-a")
        assertTrue(source.valid("user-a")); assertFalse(source.valid("user-b"))
        val first = ScreenAnalysis("question-one", "user-a", "snapshot", "Read heading.")
        assertTrue(first.claim("user-a", 1)); assertFalse(first.claim("user-a", 5001))
        assertTrue(source.valid("user-a"))
        val next = ScreenAnalysis("question-two", "user-a", "snapshot", "Read footer.")
        assertTrue(next.claim("user-a", 600_000)); assertTrue(source.valid("user-a"))
        source.revoke(); assertFalse(source.valid("user-a"))
        first.revoke(); next.revoke(); assertFalse(next.claim("user-a", 900_000))
    }
    @Test fun watchingDoesNotExpireAfterTwoMinutesButStillLimitsFrames() {
        val stream = ScreenAnalysis("watch", "user-a", "stream", "Describe.")
        assertFalse(stream.claim("user-b", 1)); assertTrue(stream.claim("user-a", 1)); assertFalse(stream.claim("user-a", 2))
        assertTrue(stream.claim("user-a", 5001)); assertTrue(stream.claim("user-a", 600_000))
        stream.revoke(); assertFalse(stream.claim("user-a", 900_000))
    }
    @Test fun concurrentScreenshotCallbacksClaimOnlyOneFrame() {
        val request = ScreenAnalysis("question", "user-a", "snapshot", "Describe.")
        val count = AtomicInteger()
        val threads = List(8) { Thread { if (request.claim("user-a", 1)) count.incrementAndGet() } }
        threads.forEach { it.start() }; threads.forEach { it.join() }; assertEquals(1, count.get())
    }
}
