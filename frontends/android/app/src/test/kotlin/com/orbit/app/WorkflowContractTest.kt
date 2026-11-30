package com.orbit.app

import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import kotlin.random.Random

class WorkflowContractTest {
    private val contract = Json.parseToJsonElement(File(System.getProperty("orbit.workflowContract")).readText()).jsonObject
    private fun step(name: String) = contract.getValue("steps").jsonArray.map { it.jsonObject }.first { it.getValue("name").jsonPrimitive.content == name }
    private fun response(name: String) = step(name).getValue("response").jsonObject
    private val privateValues = listOf("Alice Example", "alice@example.org")
    private fun args(json: String) = Json.parseToJsonElement(json).jsonObject

    @Test fun replaysRecordedBackendStates() {
        val draft = response("draft_from_session")
        assertFalse("the assistant never gets the review digest", "digest" in draft)
        assertEquals(draft, WorkflowModel.modelView(draft))
        val card = response("draft_card")
        assertTrue("digest" in card)
        assertFalse("digest" in WorkflowModel.modelView(card))
        val steps = WorkflowModel.steps(card.getValue("definition").jsonObject["steps"] as JsonArray)
        assertEquals(listOf("Open https://forms.example/apply", "Fill “Full name”, “Email”, “Cover note”", "click “Submit application”"), steps.map(WorkflowModel::describeStep))
        assertEquals(listOf("consequential"), (card["effects"] as JsonArray).map { it.jsonObject }.filter { WorkflowModel.text(it, "effect") == "consequential" }.map { WorkflowModel.text(it, "effect") })
        val run = response("run_waiting_batch").getValue("run").jsonObject
        assertEquals("Needs your approval", WorkflowModel.label(WorkflowModel.text(run, "status")))
        assertNotNull(WorkflowModel.text(WorkflowModel.waiting(run), "batch"))
        val batch = response("batch").getValue("actions").jsonArray.map { it.jsonObject }
        assertEquals(3, batch.size); assertTrue(BrowserSessionModel.describe(batch[0]).startsWith("Type “"))
        assertEquals("s3", WorkflowModel.text(WorkflowModel.waiting(response("run_waiting_submit")), "path"))
        assertEquals("Click button \"Submit application\"", BrowserSessionModel.describe(response("submit_action").getValue("action").jsonObject))
        assertEquals("card_only", WorkflowModel.text(response("answer_private_refused").getValue("detail").jsonObject, "code"))
        assertEquals("Cancelled", WorkflowModel.label(WorkflowModel.text(response("cancelled"), "status")))
        for (name in listOf("draft_from_session", "draft_card", "run_waiting_batch", "run_waiting_submit", "cancelled"))
            privateValues.forEach { assertFalse("$name carries a private value", step(name).toString().contains(it)) }
    }

    @Test fun aSavedDraftIsAFactInTheSameWordsEverywhere() = assertEquals("Orbit saved “client call” when the user said yes. Tell them in a few words and call nothing else.", WorkflowModel.savedResult("client call").getValue("message"))

    @Test fun savedDraftsAreToldInTheSameWordsEverywhere() = assertEquals("Save the workflow “client call”. They can say “run client call” to use it.", WorkflowModel.savedSummary("client call"))

    @Test fun modelCannotSaveApproveChooseOrSendPrivateValues() {
        for (bad in listOf("""{"operation":"save","draftId":"x"}""", """{"operation":"approve"}""", """{"operation":"choose","runId":"x"}""", """{"operation":"values"}""",
                """{"operation":"run","workflow":"x","digest":"${"f".repeat(64)}"}""", """{"operation":"skip_item"}""", """{"operation":"status","runId":"../drafts"}"""))
            assertThrows(bad, IllegalArgumentException::class.java) { WorkflowModel.request(args(bad), "op", "UTC") }
        val run = WorkflowModel.request(args("""{"operation":"run","workflow":"apply to form","paramsJson":"{\"cover_note\":\"Hi\"}"}"""), "op-1", "Asia/Kolkata")
        assertEquals("/runs/start", run.path)
        assertEquals(setOf("workflow", "params", "timezone", "operationId"), run.body!!.keys)
        val update = WorkflowModel.request(args("""{"operation":"update_draft","draftId":"00000000-0000-4000-8000-000000000001","changesJson":"[{\"op\":\"set_meta\"}]"}"""), "op", "UTC", 4)
        assertEquals("/drafts/00000000-0000-4000-8000-000000000001/changes", update.path)
        assertEquals(4, update.body!!.getValue("expectedRevision").jsonPrimitive.int)
    }

    @Test fun onlyLocalSuccessesAreTraced() {
        assertEquals("cards", WorkflowModel.text(WorkflowModel.traceEvent("show_task_card", args("""{"kind":"note","title":"t","body":"b"}"""), args("""{"status":"displayed"}""")), "capability"))
        assertEquals("device", WorkflowModel.text(WorkflowModel.traceEvent(ChromeActions.NAME, args("""{"action":"open","url":"https://notes.example/"}"""), args("""{"status":"opening"}""")), "capability"))
        assertNull(WorkflowModel.traceEvent("show_task_card", args("""{"kind":"note"}"""), args("""{"status":"error"}""")))
        assertNull(WorkflowModel.traceEvent("browse_web", args("""{"operation":"navigate"}"""), args("""{"status":"ok"}""")))
        assertNull(WorkflowModel.traceEvent(ChromeActions.NAME, args("""{"action":"capabilities"}"""), args("""{"status":"ok"}""")))
    }

    /** Seeded random property: a request is built iff every key is allowed and the operation is the assistant's. */
    @Test fun requestAcceptsExactlyAllowedShapes() {
        val random = Random(20261119)
        val keys = WorkflowModel.modelFields + listOf("digest", "values", "indices", "approve", "expectedRevision")
        val operations = WorkflowModel.operations + listOf("save", "approve", "choose", "values", "continue", "")
        val id = "00000000-0000-4000-8000-000000000001"
        repeat(500) {
            val chosen = keys.shuffled(random).take(random.nextInt(1, 5)).toSet() + "operation"
            val operation = operations.random(random)
            val value = buildJsonObject {
                chosen.forEach { key -> when (key) { "operation" -> put(key, operation); "draftId", "runId" -> put(key, id); "changesJson" -> put(key, "[{}]"); "paramsJson" -> put(key, "{}"); "outputJson" -> put(key, "[]"); else -> put(key, "v${random.nextInt(9)}") } }
                listOf("workflow", "name", "draftId", "runId", "path", "param", "ref", "changesJson").forEach { if (it !in chosen) put(it, if (it.endsWith("Id")) id else if (it == "changesJson") "[{}]" else "x") }
            }
            val valid = value.keys.all { it in WorkflowModel.modelFields } && operation in WorkflowModel.operations
            val result = runCatching { WorkflowModel.request(value, "op", "UTC") }
            assertEquals("$value", valid, result.isSuccess)
            result.getOrNull()?.body?.let { body -> assertFalse("digest" in body || "indices" in body || "values" in body) }
        }
    }
}
