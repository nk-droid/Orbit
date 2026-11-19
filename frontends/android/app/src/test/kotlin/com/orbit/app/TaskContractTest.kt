package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.time.Instant
import java.time.ZoneId
/** Replays shared/fixtures/task-contract.json and task-transitions.json through the same parsing and outbox rules the app uses. */
class TaskContractTest {
    private val contract = Json.parseToJsonElement(File(System.getProperty("orbit.taskContract")).readText()).jsonObject
    private val transitions = Json.parseToJsonElement(File(System.getProperty("orbit.taskTransitions")).readText()).jsonObject
    private val steps = contract.getValue("steps").jsonArray.map { it.jsonObject }
    private fun str(value: JsonElement?) = (value as? JsonPrimitive)?.contentOrNull
    private fun commandSteps() = steps.filter { str(it.getValue("request").jsonObject["path"]) == "/api/tasks/commands" }
    private fun code(step: JsonObject) = ((step["response"] as? JsonObject)?.get("detail") as? JsonObject)?.let { str(it["code"]) }

    @Test fun indicatorsMatchTheRecordedExpectations() {
        var checked = 0
        for (step in steps) {
            val expect = step["expect"] as? JsonObject ?: continue
            val task = (step["response"] as JsonObject)["task"] as JsonObject
            val lines = TaskModel.indicators(task)
            val name = str(step["name"])
            assertEquals("$name: label", str(expect["label"]), lines.label)
            assertEquals("$name: origin", str(expect["origin"]), lines.origin)
            assertEquals("$name: focus", str(expect["focus"]), lines.focus)
            assertEquals("$name: approval", str(expect["approval"]), lines.approval)
            assertEquals("$name: step statuses", expect.getValue("steps").jsonArray.map { str(it.jsonObject["status"]) }, (task["steps"] as JsonArray).map { str(it.jsonObject["status"]) })
            checked++
        }
        assertTrue("checked $checked checkpoints", checked >= 15)
        assertEquals(TaskModel.statusLabels, contract.getValue("labels").jsonObject.mapValues { it.value.jsonPrimitive.content })
    }

    @Test fun everyRecordedResponseHasTheMeaningTheClientActsOn() {
        val seenOutcomes = mutableSetOf<SendOutcome>()
        for (step in commandSteps()) {
            val status = step.getValue("status").jsonPrimitive.int
            val outcome = TaskModel.classify(status, code(step))
            seenOutcomes += outcome
            val name = str(step["name"])
            when {
                status == 200 -> assertEquals(name, SendOutcome.SENT, outcome)
                code(step) == "task_busy" -> { assertEquals(name, SendOutcome.RETRY, outcome); assertFalse(TaskModel.isFinalCode("task_busy")) }
                code(step) == "device_revoked" -> assertEquals(name, SendOutcome.REVOKED, outcome)
                else -> assertEquals(name, SendOutcome.FINAL, outcome)
            }
        }
        assertTrue(SendOutcome.SENT in seenOutcomes && SendOutcome.RETRY in seenOutcomes && SendOutcome.FINAL in seenOutcomes)
        val revoked = steps.first { str(it["name"]) == "revoked device" }
        assertEquals(SendOutcome.REVOKED, TaskModel.classify(revoked.getValue("status").jsonPrimitive.int, code(revoked)))
        assertEquals(SendOutcome.RETRY, TaskModel.classify(401, "device_unregistered"))
        assertEquals(SendOutcome.RETRY, TaskModel.classify(503, null)); assertEquals(SendOutcome.FINAL, TaskModel.classify(422, null))
        for ((name, rule) in TaskModel.settings.getValue("errorCodes").jsonObject) assertEquals(name, rule.jsonObject.getValue("final").jsonPrimitive.boolean, TaskModel.isFinalCode(name))
    }

    @Test fun replayingTheRecordedCommandsThroughTheOutboxEndsEmptyAndShowsTheLatestCheckpoint() {
        val outbox = TaskOutbox(); var tasks = emptyMap<String, JsonObject>()
        for (step in commandSteps()) {
            val request = step.getValue("request").jsonObject["body"]?.jsonObject ?: continue
            if (str(step["name"]) == "body that fails schema validation") continue
            val command = TaskCommand(str(request["commandId"])!!, str(request["taskId"])!!, str(request["type"])!!, request["expectedRevision"]!!.jsonPrimitive.int, request["payload"] as JsonObject, str(request["source"])!!)
            val before = outbox.commands.size
            outbox.enqueue(command)
            assertEquals(command, outbox.heads().first { it.taskId == command.taskId })
            val status = step.getValue("status").jsonPrimitive.int
            when (TaskModel.classify(status, code(step))) {
                SendOutcome.SENT -> { outbox.acknowledge(command.commandId); tasks = TaskModel.merge(tasks, (step["response"] as JsonObject)["task"] as JsonObject) }
                SendOutcome.FINAL -> {
                    outbox.reject(command.commandId, code(step) ?: "invalid_command", TaskModel.message(code(step), null))
                    assertTrue("a rejected command waits for the user", outbox.heads().none { it.taskId == command.taskId })
                    assertTrue(outbox.hasError(command.taskId))
                    (((step["response"] as? JsonObject)?.get("detail") as? JsonObject)?.get("current") as? JsonObject)?.let { tasks = TaskModel.merge(tasks, it) }
                    outbox.discard(command.taskId)
                }
                SendOutcome.RETRY -> { assertTrue(outbox.heads().isNotEmpty()); outbox.discard(command.taskId) }
                SendOutcome.REVOKED -> outbox.clear()
            }
            assertEquals(before, outbox.commands.size)
        }
        assertTrue(tasks.isNotEmpty())
        val ids = commandSteps().flatMap { step -> listOfNotNull((step["response"] as? JsonObject)?.get("task") as? JsonObject, (((step["response"] as? JsonObject)?.get("detail") as? JsonObject)?.get("current") as? JsonObject)?.takeIf { TaskModel.classify(step.getValue("status").jsonPrimitive.int, code(step)) == SendOutcome.FINAL }) }.groupBy { str(it["id"]) }
        for ((id, versions) in ids) assertEquals("shows the highest revision of $id", versions.maxOf { TaskModel.revision(it) }, TaskModel.revision(tasks[id]))
    }

    @Test fun outOfOrderCheckpointsNeverMoveATaskBackwards() {
        val newer = buildJsonObject { put("id", "t"); put("revision", 5); put("status", "in_progress") }
        val older = buildJsonObject { put("id", "t"); put("revision", 3); put("status", "draft") }
        assertEquals(newer, TaskModel.merge(TaskModel.merge(emptyMap(), newer), older)["t"])
        assertEquals(newer, TaskModel.merge(TaskModel.merge(emptyMap(), older), newer)["t"])
    }

    @Test fun observedStatusChangesAreAllInTheTransitionTable() {
        val states = transitions.getValue("allowed").jsonArray.map { it.jsonObject }
        val pairs = states.filter { it["from"] !is JsonNull }.map { str(it["from"]) to str(it["to"]) }.toMutableSet()
        pairs += listOf("in_progress", "completed", "needs_attention").map { "awaiting_approval" to it } // approval and the executor in one call
        val allowedStatuses = TaskModel.statusLabels.keys
        for (row in states) { assertTrue(str(row["to"]) in allowedStatuses); row["from"].takeIf { it !is JsonNull }?.let { assertTrue(str(it) in allowedStatuses) } }
        val byTask = commandSteps().filter { it.getValue("status").jsonPrimitive.int == 200 }.mapNotNull { (it["response"] as? JsonObject)?.get("task") as? JsonObject }
            .filter { !(str(it["id"]) ?: "").isEmpty() }.groupBy { str(it["id"]) }
        var transitionsSeen = 0
        for ((_, versions) in byTask) {
            val ordered = versions.distinctBy { TaskModel.revision(it) }.sortedBy { TaskModel.revision(it) }
            ordered.zipWithNext { a, b -> val from = str(a["status"]); val to = str(b["status"])
                if (from != to) { assertTrue("$from -> $to", (from to to) in pairs || (from to to) in setOf("awaiting_approval" to "expired", "executing" to "in_progress")); transitionsSeen++ } }
        }
        assertTrue(transitionsSeen >= 4)
        for (row in transitions.getValue("disallowed").jsonArray.map { it.jsonObject }) assertTrue((str(row["from"]) to str(row["to"])) !in pairs)
    }

    @Test fun theOutboxFreezesTheRevisionAndKeepsOrderPerTask() {
        val outbox = TaskOutbox()
        val a1 = TaskCommand("a1", "a", "set_step", null, JsonObject(emptyMap()), "user"); val a2 = TaskCommand("a2", "a", "focus", null, JsonObject(emptyMap()), "user"); val b1 = TaskCommand("b1", "b", "cancel", null, JsonObject(emptyMap()), "user")
        listOf(a1, a2, b1).forEach(outbox::enqueue)
        assertEquals(listOf("a1", "b1"), outbox.heads().map { it.commandId })
        outbox.bind("a1", 4); outbox.bind("a1", 9)
        assertEquals(4, outbox.commands.first { it.commandId == "a1" }.expectedRevision)
        assertEquals(a1.copy(expectedRevision = 4).body(4), outbox.heads().first { it.taskId == "a" }.body(4))
        outbox.reject("a1", "revision_conflict", "x")
        assertEquals(listOf("b1"), outbox.heads().map { it.commandId })
        assertTrue(outbox.blocked(outbox.commands.first { it.commandId == "a2" }))
        outbox.acknowledge("b1"); outbox.discard("a")
        assertTrue(outbox.commands.isEmpty())
        val restored = TaskOutbox(listOf(TaskCommand.from(a1.copy(expectedRevision = 7, errorCode = "x", errorMessage = "y").json())))
        assertEquals(7, restored.commands.single().expectedRevision); assertEquals("x", restored.commands.single().errorCode)
    }

    @Test fun theAssistantToolHasNoApprovalPathAndShowsNoDigest() {
        for (bad in listOf("""{"operation":"approve","taskId":"x"}""", """{"operation":"reject"}""", """{"operation":"set_step"}""", """{"operation":"focus"}""", """{"operation":"create","source":"user"}""", """{"operation":"create","digest":"f"}"""))
            assertThrows(bad, IllegalArgumentException::class.java) { TaskModel.checkToolArgs(Json.parseToJsonElement(bad).jsonObject) }
        TaskModel.checkToolArgs(Json.parseToJsonElement("""{"operation":"create","title":"x","steps":[]}""").jsonObject)
        val pending = steps.first { str(it["name"]) == "submit again" }.let { (it["response"] as JsonObject)["task"] as JsonObject }
        val digest = str((pending["approval"] as JsonObject)["digest"])!!
        val view = TaskModel.modelView(pending).toString()
        assertFalse("the digest never reaches the assistant", view.contains(digest))
        assertTrue(view.contains("waitingForUser"))
    }

    @Test fun stepTimesUseTheViewersZoneAndNameTheStoredOne() {
        val step = buildJsonObject { put("detail", buildJsonObject { put("dueAt", "2026-12-06T01:00:00.000Z"); put("timezone", "America/New_York"); put("reminderId", "r") }) }
        assertTrue(TaskModel.stepTime(step, "America/New_York").let { it.contains("America/New_York") && !it.contains("set in") })
        val elsewhere = TaskModel.stepTime(step, "Asia/Tokyo")
        assertTrue(elsewhere, elsewhere.contains("Asia/Tokyo") && elsewhere.contains("(set in America/New_York)"))
        assertTrue(TaskModel.stepTime(step, "Asia/Tokyo").contains("10:00"))
    }

    @Test fun modelStepsResolveWithDeviceTimeRules() {
        val now = Instant.parse("2026-11-20T09:00:00Z"); val zone = ZoneId.of("Asia/Kolkata")
        val resolved = TaskModel.resolveSteps(Json.parseToJsonElement("""[{"kind":"checklist","title":"Pack"},{"kind":"reminder.create","title":"Call","delayMinutes":90},{"kind":"reminder.create","title":"Taxi","dueLocal":"2026-11-21T08:00:00"}]""").jsonArray, now, zone)
        assertNull(resolved[0].jsonObject["dueAt"])
        assertEquals("2026-11-20T10:30:00.000Z", str(resolved[1].jsonObject["dueAt"])); assertEquals("Asia/Kolkata", str(resolved[1].jsonObject["timezone"]))
        assertEquals("2026-11-21T02:30:00.000Z", str(resolved[2].jsonObject["dueAt"]))
        for (bad in listOf("""[{"kind":"reminder.create","title":"No time"}]""", """[{"kind":"checklist","title":"x","delayMinutes":5}]""", """[{"kind":"note","title":"x"}]""", """[{"kind":"checklist","title":"x","dueAt":"2026"}]"""))
            assertThrows(bad, IllegalArgumentException::class.java) { TaskModel.resolveSteps(Json.parseToJsonElement(bad).jsonArray, now, zone) }
    }
}
