package com.orbit.app

import androidx.compose.runtime.*
import kotlinx.serialization.json.*

data class SetupProgress(val active: Boolean = true, val index: Int = 0, val services: List<String> = emptyList(), val actionRequested: Boolean = false, val error: String = "")

/** Account-bound local choices only. No network, permissions, microphone, or capture APIs. */
class SetupStore(val definition: JsonObject, private val read: (String) -> String?, private val write: (String, String) -> Boolean, val readiness: () -> JsonObject) {
    var progress by mutableStateOf(SetupProgress()); private set
    private var owner: String? = null
    val steps get() = definition.getValue("steps").jsonArray
    val step get() = steps[progress.index].jsonObject
    val stepId get() = step.getValue("id").jsonPrimitive.content
    private val services get() = definition.getValue("services").jsonArray.map { it.jsonPrimitive.content }
    private fun key() = "v1:$owner"
    fun canContinue(): Boolean {
        val ready = readiness()
        return when (stepId) {
            "google" -> ready["googleConfigured"] == JsonPrimitive(true) && (ready["googleConnections"] as? JsonPrimitive)?.intOrNull?.let { it > 0 } == true && progress.services.all { JsonPrimitive(it) in (ready["googleServices"] as? JsonArray ?: JsonArray(emptyList())) }
            "notifications" -> ready["notificationsEnabled"] == JsonPrimitive(true)
            "voice" -> ready["voiceEnabled"] == JsonPrimitive(true)
            "screen" -> ready["screenReady"] == JsonPrimitive(true)
            else -> true
        }
    }
    fun activate(uid: String?) {
        owner = uid
        progress = if (uid == null) SetupProgress(active = false) else runCatching {
            val row = Json.parseToJsonElement(read(key()) ?: "null").jsonObject
            val id = when (row.getValue("version").jsonPrimitive.int) {
                1 -> listOf("google", "notifications", "voice", "screen", "done").getOrNull(row.getValue("index").jsonPrimitive.int)
                2 -> row.getValue("step").jsonPrimitive.content
                else -> null
            }
            val index = steps.indexOfFirst { it.jsonObject["id"] == JsonPrimitive(id) }
            val selected = row.getValue("services").jsonArray.map { require(it.jsonPrimitive.isString); it.jsonPrimitive.content }
            require(index in steps.indices && selected.all { it in services } && selected.distinct().size == selected.size)
            SetupProgress(row.getValue("active").jsonPrimitive.boolean, index, selected)
        }.getOrDefault(SetupProgress())
    }
    private fun save(value: SetupProgress) {
        progress = value.copy(error = "")
        val data = buildJsonObject { put("version", 2); put("active", value.active); put("step", stepId); put("services", JsonArray(value.services.map(::JsonPrimitive))) }
        if (!runCatching { write(key(), data.toString()) }.getOrDefault(false)) progress = progress.copy(error = "Setup choices are available for this session. Device storage could not save them for next time.")
    }
    fun status() = buildJsonObject {
        put("status", "setup"); put("active", progress.active); put("step", stepId); put("prompt", step.getValue("prompt"))
        put("selectedServices", JsonArray(progress.services.map(::JsonPrimitive))); put("readiness", readiness()); put("actionRequested", progress.actionRequested)
        put("permissionGrantedByTool", false); put("externalActionExecuted", false)
        if (progress.error.isNotEmpty()) put("message", progress.error)
    }
    fun context() = definition.getValue("instruction").jsonPrimitive.content + "\nCurrent setup: " + status()
    fun choose(action: String) = tool(buildJsonObject { put("action", action); put("step", stepId) })
    fun restart() = tool(buildJsonObject { put("action", "restart") })
    fun tool(args: JsonObject): JsonObject = try {
        require(owner != null) { "This setup workspace has closed." }
        require(args.keys.all { it in setOf("action", "step", "services", "target") }) { "Unsupported setup fields." }
        val action = (args["action"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: error("Use a supported setup action.")
        if (action in listOf("status", "restart")) {
            require(args.keys == setOf("action")) { "This action takes only action." }
            if (action == "restart") save(progress.copy(active = true, index = 0, actionRequested = false))
            status()
        } else {
            require(progress.active && args["step"] == JsonPrimitive(stepId)) { "The setup question changed. Read setup status before answering." }
            require(action in listOf("services", "connect") || "services" !in args) { "Only services/connect can select Google apps." }
            require(action == "navigate" || "target" !in args) { "Only navigate takes a target." }
            var tap = false
            var resultStatus = "setup"
            var message = ""
            when (action) {
                "navigate" -> {
                    val index = steps.indexOfFirst { it.jsonObject["id"] == args["target"] }
                    require(index >= 0) { "Choose a supported onboarding step." }
                    save(progress.copy(index = index, actionRequested = false))
                }
                "services", "connect" -> {
                    val selected = if (action == "connect" && "services" !in args) progress.services else (args["services"] as? JsonArray)?.map { require(it.jsonPrimitive.isString); it.jsonPrimitive.content } ?: error("Choose Google service IDs.")
                    require((action == "connect" || stepId in listOf("welcome", "google")) && selected.size <= services.size && selected.all { it in services } && selected.distinct().size == selected.size) { "Choose only Gmail, Chat, Calendar, Docs, or Sheets once each." }
                    save(progress.copy(index = steps.indexOfFirst { it.jsonObject["id"] == JsonPrimitive("google") }, services = selected, actionRequested = false))
                    if (action == "connect") {
                        when {
                            selected.isEmpty() -> { resultStatus = "needs_details"; message = "Which Google apps would you like to connect: Gmail, Chat, Calendar, Docs, or Sheets?" }
                            readiness()["googleConfigured"] != JsonPrimitive(true) -> { resultStatus = "unavailable"; message = "Google connection setup is not available on this host yet. You can set up another integration or skip for now." }
                            else -> { save(progress.copy(actionRequested = true)); resultStatus = "connect_requested" }
                        }
                    }
                }
                "prepare" -> {
                    require(stepId != "done") { "Choose Finish setup or go back." }
                    require(stepId != "google" || progress.services.isNotEmpty() && readiness()["googleConfigured"] == JsonPrimitive(true)) { "Select Google apps and wait for the host to configure Google services. You can skip this step for now." }
                    save(progress.copy(actionRequested = true)); tap = true
                }
                "back" -> save(progress.copy(index = maxOf(0, progress.index - 1), actionRequested = false))
                "dismiss" -> save(progress.copy(active = false, actionRequested = false))
                "next", "skip" -> {
                    require(action == "skip" || canContinue()) { "This step is not ready. Use its button and finish the user controls, or say Skip for now." }
                    save(progress.copy(index = minOf(steps.lastIndex, progress.index + 1), active = stepId != "done", actionRequested = false))
                }
                else -> error("Unsupported setup action. This tool cannot approve external services.")
            }
            buildJsonObject {
                status().forEach { (key, value) -> put(key, value) }; put("status", resultStatus)
                if (message.isNotEmpty()) put("message", message)
                if (resultStatus == "needs_details") put("missing", JsonArray(listOf(JsonPrimitive("services"))))
                if (resultStatus == "connect_requested") put("services", JsonArray(progress.services.map(::JsonPrimitive)))
                if (tap) { put("status", "requires_tap"); put("message", "Use ${step.getValue("button").jsonPrimitive.content} in onboarding to finish the real permission or browser step.") }
            }
        }
    } catch (error: Exception) {
        val message = error.message ?: "Setup could not change."
        if (owner != null) progress = progress.copy(error = message)
        buildJsonObject { status().forEach { (key, value) -> put(key, value) }; put("status", "error"); put("error", message) }
    }
}
