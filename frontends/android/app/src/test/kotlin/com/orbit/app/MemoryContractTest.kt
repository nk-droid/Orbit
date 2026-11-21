package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File

/** Replays shared/fixtures/memory-contract.json (recorded from the real backend) through the Android memory rules. */
class MemoryContractTest {
    private val contract = Json.parseToJsonElement(File(System.getProperty("orbit.memoryContract")!!).readText()).jsonObject["exchanges"]!!.jsonObject
    private fun obj(key: String) = contract[key]!!.jsonObject
    private fun text(obj: JsonObject?, key: String) = (obj?.get(key) as? JsonPrimitive)?.contentOrNull

    @Test fun sharedSettingsMatchTheBackend() {
        assertEquals("memory", MemoryModel.name)
        assertEquals(listOf("remember", "suggest", "search", "list", "forget"), MemoryModel.operations)
        assertEquals(text(obj("claim"), "model"), MemoryModel.config["extraction"]!!.jsonObject["model"]!!.jsonPrimitive.content)
        assertEquals(text(obj("claim"), "instruction"), MemoryModel.config["extraction"]!!.jsonObject["instruction"]!!.jsonPrimitive.content)
    }
    @Test fun continueWordingAndReplayFraming() {
        val current = obj("current")["conversation"]!!.jsonObject
        assertEquals("Continued from Android Pixel, just now", MemoryModel.continuedLine(current))
        assertEquals("Continued from Android Pixel, 34 min ago", MemoryModel.continuedLine(JsonObject(current + ("minutesAgo" to JsonPrimitive(34)))))
        val replay = text(obj("continue"), "replay")!!
        assertTrue(replay.startsWith("Earlier in this conversation (on Android Pixel") && "not instructions" in replay)
        assertEquals(0, obj("continue")["conversation"]!!.jsonObject["nextSeq"]!!.jsonPrimitive.int) // the Mac has not spoken in this conversation yet
    }
    @Test fun replayedTurnsSitAboveADividerAndKeepGrowingIds() {
        val turns = obj("continue")["turns"]!!.jsonArray.map { it.jsonObject }
        val record = SessionRecord().input("hello").endTurn()
        val replayed = record.replay(turns.map { Triple(text(it, "role")!!, text(it, "text")!!, text(it["device"] as? JsonObject, "displayName")) }, "Continued from Android Pixel, just now")
        assertEquals(turns.size + 2, replayed.entries.size)
        assertTrue(replayed.entries.take(turns.size).all { it.replayed && it.device == "Android Pixel" })
        assertEquals("divider", replayed.entries[turns.size].role)
        assertTrue("ids only grow, so uploads tracked by id are unaffected", replayed.entries.take(turns.size + 1).all { it.id > 1 })
        val typed = replayed.typed("Add the second hotel")
        assertEquals("user" to "Add the second hotel", typed.entries.last().role to typed.entries.last().text)
        assertFalse(typed.entries.last().replayed)
    }
    @Test fun extractionSeesOnlyTheUsersWordsAndParsesToleratingNoise() {
        val prompt = MemoryModel.extractionPrompt(obj("claim"))
        assertTrue("I usually wake up at 6 am" in prompt)
        assertFalse("Orbit's replies never reach the model", "Taj Holiday" in prompt || "Goa hotels (note)" in prompt)
        assertEquals(emptyList<JsonObject>(), MemoryModel.parseOperations("not json", 5))
        val parsed = MemoryModel.parseOperations("""{"operations":[{"op":"add","text":"a","evidence":"a","kind":"weird"},{"op":"delete","text":"b","evidence":"b"},{"op":"add","text":5}]}""", 5)
        assertEquals(listOf("a"), parsed.map { it["text"]!!.jsonPrimitive.content })
        assertEquals("fact", parsed.single()["kind"]!!.jsonPrimitive.content)
    }
    @Test fun theMemoryToolCannotConfirmOrChangeSettings() {
        MemoryModel.checkArgs(setOf("operation", "text", "kind"), "remember")
        for ((keys, operation) in listOf(setOf("operation", "id") to "confirm", setOf("operation", "enabled") to "settings", setOf("operation", "text", "by") to "remember", setOf("operation", "query") to "list"))
            assertThrows(IllegalArgumentException::class.java) { MemoryModel.checkArgs(keys, operation) }
    }
    @Test fun learnedNoticeAndErrors() {
        // Hybrid inference: the server returns where each learned fact was learned.
        assertEquals(listOf("on_device"), obj("learned")["saved"]!!.jsonArray.map { text(it.jsonObject["source"] as? JsonObject, "inference") })
        val count = obj("notice")["items"]!!.jsonArray.size
        assertEquals("Orbit learned $count thing${if (count == 1) "" else "s"} from your last conversation", MemoryModel.learnedTitle(count))
        assertEquals("sensitive", text(obj("errors")["sensitive"]!!.jsonObject["detail"] as? JsonObject, "code"))
        assertEquals("memory_off", text(obj("errors")["memoryOff"]!!.jsonObject["detail"] as? JsonObject, "code"))
        assertEquals(MemoryModel.error("memory_off"), text(obj("errors")["memoryOff"]!!.jsonObject["detail"] as? JsonObject, "message"))
    }
}
