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
            val index = row.getValue("index").jsonPrimitive.int
            val selected = row.getValue("services").jsonArray.map { require(it.jsonPrimitive.isString); it.jsonPrimitive.content }
            require(row["version"] == JsonPrimitive(1) && index in steps.indices && selected.all { it in services } && selected.distinct().size == selected.size)
            SetupProgress(row.getValue("active").jsonPrimitive.boolean, index, selected)
        }.getOrDefault(SetupProgress())
    }
    private fun save(value: SetupProgress) {
        progress = value.copy(error = "")
        val data = buildJsonObject { put("version", 1); put("active", value.active); put("index", value.index); put("services", JsonArray(value.services.map(::JsonPrimitive))) }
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
        require(args.keys.all { it in setOf("action", "step", "services") }) { "Unsupported setup fields." }
        val action = (args["action"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: error("Use a supported setup action.")
        if (action in listOf("status", "restart")) {
            require(args.keys == setOf("action")) { "This action takes only action." }
            if (action == "restart") save(progress.copy(active = true, index = 0, actionRequested = false))
            status()
        } else {
            require(progress.active && args["step"] == JsonPrimitive(stepId)) { "The setup question changed. Read setup status before answering." }
            require(action == "services" || "services" !in args) { "Only services can change selected Google apps." }
            var tap = false
            when (action) {
                "services" -> {
                    val selected = (args["services"] as? JsonArray)?.map { require(it.jsonPrimitive.isString); it.jsonPrimitive.content } ?: error("Choose Google service IDs.")
                    require(stepId == "google" && selected.size <= services.size && selected.all { it in services } && selected.distinct().size == selected.size) { "Choose only Gmail, Chat, Calendar, Docs, or Sheets once each." }
                    save(progress.copy(services = selected, actionRequested = false))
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
            buildJsonObject { status().forEach { (key, value) -> put(key, value) }; if (tap) { put("status", "requires_tap"); put("message", "Press ${step.getValue("button").jsonPrimitive.content} in the setup card. Voice cannot grant permissions or consent.") } }
        }
    } catch (error: Exception) {
        val message = error.message ?: "Setup could not change."
        if (owner != null) progress = progress.copy(error = message)
        buildJsonObject { status().forEach { (key, value) -> put(key, value) }; put("status", "error"); put("error", message) }
    }
}
