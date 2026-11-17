package com.orbit.app

import java.time.*
import java.util.TimeZone
import org.junit.Assert.*
import org.junit.Test
import kotlinx.serialization.json.*

class DeviceTimeTest {
    @Test fun sharedTimezoneVectors() {
        val fixture = Json.parseToJsonElement(java.io.File(requireNotNull(System.getProperty("orbit.timeFixtures"))).readText()).jsonObject
        for (row in fixture.getValue("valid").jsonArray) {
            val test = row.jsonObject
            val due = DeviceTime.resolveLocal(test.getValue("local").jsonPrimitive.content, test["offset"]?.jsonPrimitive?.content, ZoneId.of(test.getValue("zone").jsonPrimitive.content))
            assertEquals(test.toString(), test.getValue("utc").jsonPrimitive.content, DeviceTime.canonical(due))
        }
        for (row in fixture.getValue("invalid").jsonArray) {
            val test = row.jsonObject
            assertThrows(test.toString(), Exception::class.java) { DeviceTime.resolveLocal(test.getValue("local").jsonPrimitive.content, test["offset"]?.jsonPrimitive?.content, ZoneId.of(test.getValue("zone").jsonPrimitive.content)) }
        }
    }
    @Test fun freshDeviceZoneAndLocalDate() {
        val previous = TimeZone.getDefault()
        try {
            TimeZone.setDefault(TimeZone.getTimeZone("Asia/Kolkata"))
            val now = Instant.parse("2026-11-16T20:00:00.123Z")
            assertEquals("2026-11-17", DeviceTime.clock(now)["localDate"])
            assertEquals("2026-11-17T01:30:00.123+05:30", DeviceTime.clock(now)["localNow"])
            TimeZone.setDefault(TimeZone.getTimeZone("America/Los_Angeles"))
            assertEquals("2026-11-16T12:00:00.123-08:00", DeviceTime.clock(now)["localNow"])
        } finally { TimeZone.setDefault(previous) }
    }
    @Test fun relativeDurationsAreIndependentOfTimezone() {
        val now = Instant.parse("2026-11-16T20:00:00.123456Z")
        assertEquals("2026-11-16T20:10:00.123Z", DeviceTime.canonical(DeviceTime.schedule(delayMinutes = 10.0, now = now)!!))
        assertThrows(Exception::class.java) { DeviceTime.schedule(dueLocal = "2026-11-16T20:30", delayMinutes = 10.0) }
    }
}
