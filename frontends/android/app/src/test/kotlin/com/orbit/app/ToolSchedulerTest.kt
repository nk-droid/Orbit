package com.orbit.app
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File

/**
 * Replays shared/fixtures/tool-scheduler.json through ToolScheduler and the `group` cases of shared/fixtures/voice-approval.json
 * through ApprovalGroup (spec: .kiro/specs/parallel-tools §4.2, §4.4, §4.5). Mirrors frontends/web/scripts/check-tool-scheduler.mjs.
 */
class ToolSchedulerTest {
    private val schedulerFile = File(System.getProperty("orbit.toolScheduler"))
    private val vectors = Json.parseToJsonElement(schedulerFile.readText()).jsonObject
    private val parallelFile = File(schedulerFile.parentFile.parentFile, "config/parallel.json")
    private val shared = Json.parseToJsonElement(parallelFile.readText()).jsonObject
    private val approval = Json.parseToJsonElement(File(System.getProperty("orbit.voiceApproval")).readText()).jsonObject.getValue("group").jsonObject
    private fun JsonElement.str(key: String) = jsonObject.getValue(key).jsonPrimitive.content
    private fun JsonElement.strings(key: String) = jsonObject.getValue(key).jsonArray.map { it.jsonPrimitive.content }

    @Test fun theBakedConfigAndToolClassesMatchSharedParallelJson() {
        assertEquals(shared.getValue("clientCalls").jsonPrimitive.int, Parallel.clientCalls); assertEquals(4, Parallel.clientCalls)
        assertEquals(shared.getValue("batchReads").jsonPrimitive.int, Parallel.batchReads)
        assertEquals(shared.getValue("group").jsonObject.getValue("max").jsonPrimitive.int, Parallel.groupMax)
        assertEquals(approval.getValue("max").jsonPrimitive.int, Parallel.groupMax)
        for ((name, kind) in shared.getValue("tools").jsonObject) assertEquals(name, if (kind.jsonPrimitive.content == "parallel") ToolScheduler.ToolClass.Parallel else ToolScheduler.ToolClass.Ordered, ToolScheduler.toolClass(name))
        assertEquals("a tool missing from the config runs ordered", ToolScheduler.ToolClass.Ordered, ToolScheduler.toolClass("future_tool"))
        assertEquals(ToolScheduler.ToolClass.Ordered, ToolScheduler.toolClass(null))
        assertEquals(shared.getValue("group").jsonObject.getValue("message").jsonPrimitive.content, Parallel.groupText("message"))
        for (key in listOf("approveAll", "rejectAll", "ownConfirmation", "intro", "title")) assertEquals(key, shared.getValue("group").jsonObject.getValue(key).jsonPrimitive.content, Parallel.groupText(key))
        assertTrue("Approve all comes before Reject all", Parallel.groupText("approveAll") == "Approve all" && Parallel.groupText("rejectAll") == "Reject all")
    }

    private data class Call(val id: String, val name: String, val units: Int, val outcome: String)
    @Test fun everySchedulerVectorGivesTheSameOrderStatusesPeakAndTiming() = runBlocking {
        val unit = vectors.getValue("unitMs").jsonPrimitive.long
        val cases = vectors.getValue("cases").jsonArray
        assertTrue(cases.size >= 8)
        for (vector in cases) {
            val name = vector.str("name")
            val calls = vector.jsonObject.getValue("calls").jsonArray.map { Call(it.str("id"), it.str("name"), it.jsonObject.getValue("units").jsonPrimitive.int, it.str("outcome")) }
            val expect = vector.jsonObject.getValue("expect").jsonObject
            val starts = mutableListOf<String>()
            val running = mutableMapOf(ToolScheduler.ToolClass.Parallel to 0, ToolScheduler.ToolClass.Ordered to 0)
            val peak = mutableMapOf(ToolScheduler.ToolClass.Parallel to 0, ToolScheduler.ToolClass.Ordered to 0)
            var alive = true
            val started = System.nanoTime()
            val results = coroutineScope {
                vector.jsonObject["switchAfterUnits"]?.jsonPrimitive?.intOrNull?.let { after -> launch { delay(after * unit); alive = false } }
                ToolScheduler.runBatch(calls, { it.name },
                    { call, _ ->
                        if (call.outcome == "cancelled") call.id to "cancelled"
                        else {
                            val kind = ToolScheduler.toolClass(call.name)
                            starts.add(call.id); running[kind] = running.getValue(kind) + 1; peak[kind] = maxOf(peak.getValue(kind), running.getValue(kind))
                            try {
                                delay(call.units * unit)
                                if (call.outcome == "throw") error("boom")
                                call.id to if (call.outcome == "error") "error" else "ok"
                            } finally { running[kind] = running.getValue(kind) - 1 }
                        }
                    },
                    { call, _ -> call.id to "error" }, alive = { alive })
            }
            val elapsed = (System.nanoTime() - started) / 1_000_000.0 / unit
            if (expect["dropped"]?.jsonPrimitive?.booleanOrNull == true) { assertNull("$name: late results are dropped", results); continue }
            assertNotNull(name, results)
            assertEquals("$name: request order", expect.strings("responses"), results!!.map { it.first })
            assertEquals("$name: statuses", expect.strings("statuses"), results.map { it.second })
            assertEquals("$name: parallel peak", expect.getValue("parallelPeak").jsonPrimitive.int, peak.getValue(ToolScheduler.ToolClass.Parallel))
            assertTrue("$name: ordered calls never overlap", peak.getValue(ToolScheduler.ToolClass.Ordered) <= 1)
            val orderedIds = calls.filter { ToolScheduler.toolClass(it.name) == ToolScheduler.ToolClass.Ordered && it.outcome != "cancelled" }.map { it.id }.toSet()
            assertEquals("$name: ordered start order", expect.strings("orderedStarts"), starts.filter { it in orderedIds })
            expect["maxUnits"]?.jsonPrimitive?.double?.let { assertTrue("$name: $elapsed units > $it", elapsed <= it) }
            expect["minUnits"]?.jsonPrimitive?.double?.let { assertTrue("$name: $elapsed units < $it", elapsed >= it - 0.5) }
        }
    }

    @Test fun aSlowParallelBatchNeverRunsMoreThanTheCapAtOnce() = runBlocking {
        var now = 0; var peak = 0
        val names = List(9) { "github" }
        val results = ToolScheduler.runBatch(names, { it }, { _, index -> now++; peak = maxOf(peak, now); delay(20); now--; index }, { _, _ -> -1 }, cap = 2)
        assertEquals((0 until 9).toList(), results); assertEquals(2, peak)
    }

    @Test fun cancellingTheBatchIsNotTurnedIntoAFailedCall() {
        val outcome = runCatching { runBlocking { kotlinx.coroutines.withTimeout(60) { ToolScheduler.runBatch(listOf("notion"), { it }, { _, _ -> delay(5_000); 1 }, { _, _ -> -1 }) } } }
        assertTrue("the timeout propagates instead of becoming a fail result", outcome.exceptionOrNull() is kotlinx.coroutines.TimeoutCancellationException)
    }

    @Test fun budgetAndTrimVectorsMatchOnEveryClient() {
        val budget = vectors.getValue("budget").jsonArray; val trim = vectors.getValue("trim").jsonArray
        assertTrue(budget.size >= 3 && trim.size >= 4)
        for (row in budget) assertEquals("budget for ${row.strings("calls")}", row.strings("trimmed").sorted(), ToolScheduler.budgetedTools(row.strings("calls")).sorted())
        for (row in trim) {
            val length = row.jsonObject.getValue("length").jsonPrimitive.int; val expected = row.jsonObject.getValue("expectLength").jsonPrimitive.int
            val value = buildJsonObject { put("card", buildJsonObject { put("markdown", "x".repeat(length)) }); put("list", buildJsonArray { add("y".repeat(length)) }) }
            val trimmed = ToolScheduler.trimForModel(row.str("tool"), value).jsonObject
            assertEquals("trim ${row.str("tool")} $length", expected, trimmed.getValue("card").jsonObject.getValue("markdown").jsonPrimitive.content.length)
            assertEquals(expected, trimmed.getValue("list").jsonArray[0].jsonPrimitive.content.length)
            assertEquals("the original is untouched", length, value.getValue("card").jsonObject.getValue("markdown").jsonPrimitive.content.length)
        }
        assertTrue(ToolScheduler.trimForModel("notion", buildJsonObject { put("n", 5); put("s", "z".repeat(3001)) }).jsonObject.getValue("s").jsonPrimitive.content.endsWith("…"))
    }

    private class Recorder(val fails: Set<String>) : MemberActions {
        val decided = mutableListOf<List<String>>()
        override suspend fun approve(member: GroupMember, via: String) { if (member.id in fails) error("review_changed"); decided.add(listOf("approve", groupKey(member), via)) }
        override suspend fun reject(member: GroupMember, via: String) { decided.add(listOf("reject", groupKey(member), via)) }
    }
    private fun member(row: JsonElement) = GroupMember(row.str("source"), row.str("id"), row.str("summary"), row.strings("targets"), row.jsonObject.getValue("voice").jsonPrimitive.boolean, row.jsonObject.getValue("tap").jsonPrimitive.boolean,
        row.jsonObject["expiresAt"]?.jsonPrimitive?.doubleOrNull, row.jsonObject["confirmText"]?.jsonPrimitive?.contentOrNull, row.jsonObject["ownQuestion"]?.jsonPrimitive?.booleanOrNull ?: false)

    @Test fun everyApprovalGroupVectorGivesTheSameStatesDecisionPromptMembersAndRefusals() = runBlocking {
        val cases = approval.getValue("cases").jsonArray
        assertTrue(cases.size >= 18)
        for (vector in cases) {
            val name = vector.str("name")
            val recorder = Recorder(vector.jsonObject["fails"]?.jsonArray?.map { it.jsonPrimitive.content }?.toSet() ?: emptySet())
            val group = ApprovalGroup(listOf("notion", "github", "google", "browser", "tasks", "workflow", "memory", "screen").associateWith { recorder })
            var prompt: String? = null; var decision: String? = null; val refused = mutableListOf<String>()
            for (step in vector.jsonObject.getValue("steps").jsonArray.map { it.jsonObject }) {
                when {
                    "add" in step -> { val added = member(step.getValue("add")); if (!group.add(added)) refused.add(groupKey(added)); prompt = group.prompt() }
                    "turn" in step -> group.seal()
                    "hear" in step -> decision = group.hear(step.getValue("hear").jsonPrimitive.content, step.getValue("via").jsonPrimitive.content)
                    "approveAll" in step -> group.approveAll()
                    "rejectAll" in step -> group.rejectAll()
                }
            }
            val entries = group.view.entries; val expect = vector.jsonObject.getValue("expect").jsonObject
            for (state in listOf("approved", "rejected", "failed", "pending")) assertEquals("$name: $state", expect.strings(state), entries.filter { it.state == state }.map { it.key })
            if ("decision" in expect) assertEquals("$name: decision", (expect.getValue("decision") as? JsonPrimitive)?.contentOrNull, decision)
            if ("prompt" in expect) assertEquals("$name: prompt", (expect.getValue("prompt") as? JsonPrimitive)?.contentOrNull, prompt)
            if ("members" in expect) assertEquals("$name: members", expect.strings("members"), entries.map { it.key })
            if ("older" in expect) assertEquals("$name: older", expect.strings("older"), group.view.older.map { it.key })
            if ("refused" in expect) assertEquals("$name: refused", expect.strings("refused"), refused)
            for (row in recorder.decided) if (row[0] == "approve" && entries.first { it.key == row[1] }.member.voice == false) assertEquals("members without spoken approval are only approved by a tap", "card", row[2])
            for (entry in entries.filter { it.state == "failed" }) assertEquals("review_changed", entry.error)
        }
    }

    @Test fun everyCardCommandVectorGivesTheSameCommand() {
        val phrases = Json.parseToJsonElement(File(System.getProperty("orbit.voiceApproval")).readText()).jsonObject.getValue("phrases").jsonObject
        val rows = phrases.getValue("vectors").jsonArray
        assertTrue(rows.size >= 12)
        for (row in rows) assertEquals(row.toString(), (row.jsonObject.getValue("expect") as? JsonPrimitive)?.contentOrNull, cardCommand(row.str("text")))
        assertNull(cardCommand(null))
        // Every phrase in the shared config maps to its own command, and a lone "please" is not a command.
        for ((command, list) in Confirmations.phrases) for (phrase in list) assertEquals("$command: $phrase", command, cardCommand(phrase))
        assertNull(cardCommand("please"))
    }
    @Test fun twoOrMoreReviewsInOneTurnGetOneQuestionOnTheLastAndNoApprovalPrompts() = runBlocking {
        val group = ApprovalGroup(mapOf("notion" to Recorder(emptySet())))
        fun review(id: String, title: String) = GroupMember("notion", id, "Add a comment to a Notion page.", listOf(title), voice = true, tap = true)
        fun response(id: String) = buildJsonObject { put("status", "review_required"); put("taskId", id); put("approvalPrompt", "Ask me $id"); put("message", "single") }
        group.add(review("a", "A"))
        val single = annotateGroup(group, listOf("notion" to response("a")))
        assertTrue("one review keeps its own approvalPrompt", single[0].containsKey("approvalPrompt") && !single[0].containsKey("groupPrompt"))
        group.add(review("b", "B")); group.add(review("c", "C"))
        val reminder = buildJsonObject { put("status", "synced") }
        val out = annotateGroup(group, listOf("notion" to response("a"), "manage_reminders" to reminder, "notion" to response("b"), "notion" to response("c"), "notion" to response("unrelated")))
        assertEquals("3 changes are ready: Add a comment to a Notion page “A”; Add a comment to a Notion page “B”; Add a comment to a Notion page “C”. Should I go ahead with all 3? Say yes or no.", out[3]["groupPrompt"]?.jsonPrimitive?.content)
        assertEquals(Parallel.groupText("message"), out[3]["message"]?.jsonPrimitive?.content); assertEquals(3, out[3]["groupSize"]?.jsonPrimitive?.int)
        for (index in listOf(0, 2)) {
            assertNull("only the last member carries the question", out[index]["groupPrompt"]); assertEquals(3, out[index]["groupSize"]?.jsonPrimitive?.int)
            assertEquals("Part of a group of changes. Ask the groupPrompt once; it comes with the last change.", out[index]["message"]?.jsonPrimitive?.content)
        }
        for (index in listOf(0, 2, 3)) assertFalse("members never carry their own approvalPrompt", out[index].containsKey("approvalPrompt"))
        assertEquals("a response from another tool is untouched", reminder, out[1])
        assertTrue("a review that isn't in the group is untouched", out[4].containsKey("approvalPrompt") && !out[4].containsKey("groupSize"))
    }
}
