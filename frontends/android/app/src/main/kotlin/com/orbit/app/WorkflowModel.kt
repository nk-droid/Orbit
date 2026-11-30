package com.orbit.app

import kotlinx.serialization.json.*

/** A backend request the assistant's workflows tool maps to. */
data class WorkflowRequest(val method: String, val path: String, val body: JsonObject?)

/** Pure saved-workflow rules shared by the store, cards and JVM tests. */
object WorkflowModel {
    val settings: JsonObject = Json.parseToJsonElement(BuildConfig.WORKFLOWS).jsonObject
    val name: String = settings.getValue("name").jsonPrimitive.content
    val statusLabels: Map<String, String> = settings.getValue("statusLabels").jsonObject.mapValues { it.value.jsonPrimitive.content }
    val effectLabels: Map<String, String> = settings.getValue("effectLabels").jsonObject.mapValues { it.value.jsonPrimitive.content }
    /** The assistant's operations. Saving, approving, choosing and private values exist only on the cards. */
    val operations = listOf("list", "describe", "draft_from_session", "update_draft", "run", "status", "step_done", "answer", "guide", "cancel_run")
    /** What Orbit is told once a draft is saved (Outcomes.kt). Same words on every client. */
    fun savedSummary(name: String) = "Save the workflow “$name”. They can say “run $name” to use it."
    fun savedResult(name: String) = mapOf("status" to "saved", "workflow" to name, "message" to "Orbit saved “$name” when the user said yes. Tell them in a few words and call nothing else.")
    val modelFields = listOf("operation", "workflow", "name", "draftId", "changesJson", "paramsJson", "runId", "path", "outputJson", "param", "value", "ref")
    val activeStatuses = setOf("running", "waiting_assistant", "waiting_device", "waiting_user", "waiting_approval")
    private val orbitId = Regex("^[0-9a-fA-F-]{36}$")

    fun text(value: JsonObject?, key: String): String? = (value?.get(key) as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull

    private fun json(raw: String?, fallback: JsonElement?): JsonElement? {
        if (raw.isNullOrEmpty()) return fallback
        require(raw.length <= 20_000) { "Pass JSON text of at most 20,000 characters." }
        return runCatching { Json.parseToJsonElement(raw) }.getOrElse { throw IllegalArgumentException("That JSON could not be read.") }
    }

    /**
     * Maps one model call to a backend request, or throws. `revision` is the draft revision the card last saw (update_draft).
     * Unknown fields and operations are refused before anything reaches the network.
     */
    fun request(args: JsonObject, operationId: String, timezone: String, revision: Int? = null): WorkflowRequest {
        require(args.keys.all { it in modelFields }) { "Unsupported workflow field. Saving, approving and choosing happen only on Orbit’s cards." }
        val operation = text(args, "operation")
        require(operation in operations) { "Unsupported workflow operation. Saving, approving and choosing happen only on Orbit’s cards." }
        fun need(key: String, max: Int = 200) = text(args, key)?.let { TextRules.trim(it) }?.takeIf { it.isNotEmpty() && TextRules.length(it) <= max } ?: throw IllegalArgumentException("$key is required.")
        fun id(key: String) = need(key, 64).also { require(orbitId.matches(it)) { "$key must be an Orbit ID." } }
        return when (operation) {
            "list" -> WorkflowRequest("GET", "", null)
            "describe" -> WorkflowRequest("GET", "/" + java.net.URLEncoder.encode(need("workflow", 120), "UTF-8").replace("+", "%20"), null)
            "draft_from_session" -> WorkflowRequest("POST", "/drafts", buildJsonObject { put("name", need("name", 80)) })
            "update_draft" -> {
                val changes = json(text(args, "changesJson"), null) as? JsonArray
                require(changes != null && changes.isNotEmpty()) { "changesJson must be a JSON list of changes." }
                WorkflowRequest("POST", "/drafts/${id("draftId")}/changes", buildJsonObject { put("expectedRevision", revision ?: 1); put("changes", changes) })
            }
            "run" -> {
                val params = json(text(args, "paramsJson"), JsonObject(emptyMap())) as? JsonObject ?: throw IllegalArgumentException("paramsJson must be a JSON object of public values.")
                WorkflowRequest("POST", "/runs/start", buildJsonObject {
                    put("workflow", need("workflow", 120)); put("params", JsonObject(params.mapValues { JsonPrimitive((it.value as? JsonPrimitive)?.contentOrNull ?: it.value.toString()) }))
                    put("timezone", timezone); put("operationId", operationId)
                })
            }
            "status" -> WorkflowRequest("GET", "/runs/${id("runId")}", null)
            "step_done" -> WorkflowRequest("POST", "/runs/${id("runId")}/step-done", buildJsonObject { put("path", need("path")); put("output", json(text(args, "outputJson"), JsonNull) ?: JsonNull); put("operationId", operationId) })
            "answer" -> WorkflowRequest("POST", "/runs/${id("runId")}/answer", buildJsonObject { put("param", need("param", 32)); put("value", TextRules.take(text(args, "value") ?: "", 2000)) })
            "guide" -> WorkflowRequest("POST", "/runs/${id("runId")}/guide", buildJsonObject { put("path", need("path")); put("ref", need("ref", 16)) })
            else -> WorkflowRequest("POST", "/runs/${id("runId")}/cancel", JsonObject(emptyMap()))
        }
    }

    /** What the assistant sees of a draft: never the review digest. */
    fun modelView(value: JsonObject): JsonObject = JsonObject(value.filterKeys { it != "digest" }.mapValues { (key, item) ->
        if (key == "draft" && item is JsonObject) JsonObject(item.filterKeys { it != "digest" }) else item })

    fun steps(value: JsonArray?): List<JsonObject> = value?.flatMap { element -> val step = element.jsonObject; listOf(step) + steps(step["steps"] as? JsonArray) } ?: emptyList()

    fun describeStep(step: JsonObject): String {
        val args = step["args"] as? JsonObject
        fun target(value: JsonElement?) = (value as? JsonObject)?.let { "“${text(it, "name")}”" } ?: "an element"
        return when (text(step, "kind")) {
            "collect" -> "Orbit collects ${text(step, "into")} (up to ${text(step, "max")})"
            "assist" -> "Orbit writes ${text(step, "into")}"
            "choose" -> "You choose: ${text(step, "title")}"
            "ask" -> "You provide ${text(step, "param")}"
            "foreach" -> "For each ${text(step, "as")}: " + ((step["steps"] as? JsonArray)?.joinToString("; ") { describeStep(it.jsonObject) } ?: "")
            "if" -> "If ${text(step["when"] as? JsonObject, "output")}: " + ((step["steps"] as? JsonArray)?.joinToString("; ") { describeStep(it.jsonObject) } ?: "")
            else -> when (text(step, "capability")) {
                "browser" -> when (text(step, "op")) {
                    "open" -> "Open ${text(args, "url")}"
                    "find" -> "Find “${text(args, "text")}”"
                    "fill" -> "Fill " + ((args?.get("fields") as? JsonArray)?.joinToString(", ") { target(it.jsonObject["target"]) } ?: "")
                    "attach" -> "Attach ${text(args, "document")} with ${target(args?.get("target"))}"
                    else -> "${text(args, "action") ?: "Use"} " + if (text(args, "action") == "press") text(args, "key") else target(args?.get("target"))
                }
                "reminders" -> (if (text(step, "op") == "complete") "Complete" else if (text(step, "op") == "list") "List" else "Create") + " reminder" + (text(args, "title")?.let { " “$it”" } ?: "")
                "cards" -> "Show a ${text(step, "op")} card “${text(args, "title")}”"
                "device" -> "On your device: open Chrome ${text(args, "url") ?: text(args, "query") ?: ""}".trim()
                "google" -> "Google ${text(args, "service")}: ${text(args, "toolName")}"
                else -> "${text(step, "capability")} ${text(step, "op")}"
            }
        }
    }

    /** Successful local actions become trace events (metadata only), so a session can be saved. Returns null for anything else. */
    fun traceEvent(name: String, args: JsonObject, result: JsonObject): JsonObject? {
        val status = text(result, "status")
        if (name == "show_task_card" && status == "displayed" && text(args, "kind") in listOf("note", "checklist"))
            return buildJsonObject { put("capability", "cards"); put("op", text(args, "kind")); put("args", JsonObject(args.filterKeys { it in listOf("kind", "title", "body", "items") })) }
        if (name == ChromeActions.NAME && status in listOf("requires_tap", "opening", "opened", "ok") && text(args, "action") in listOf("open", "search", "new_tab", "new_window", "navigate"))
            return buildJsonObject { put("capability", "device"); put("op", "open_chrome"); put("args", args) }
        return null
    }

    fun waiting(run: JsonObject?): JsonObject? = run?.get("waiting") as? JsonObject
    fun label(status: String?) = statusLabels[status] ?: status ?: ""
}
