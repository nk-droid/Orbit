package com.orbit.app

import kotlinx.serialization.json.*
import java.net.URI

/** Pure browse_web rules shared by the store, card and JVM tests. */
object BrowserSessionModel {
    val settings: JsonObject = Json.parseToJsonElement(BuildConfig.BROWSER_AUTOMATION).jsonObject
    val operations: Set<String> = settings.getValue("operations").jsonObject.keys
    val labels: Map<String, String> = settings.getValue("labels").jsonObject.mapValues { it.value.jsonPrimitive.content }
    val notice: String = settings.getValue("cloudNotice").jsonPrimitive.content
    val modelFields = listOf("operation", "url", "ref", "element", "text", "submit", "values", "key", "tabAction", "index", "seconds", "direction", "accept")
    val scrollDirections: List<String> = settings.getValue("scrollDirections").jsonArray.map { it.jsonPrimitive.content }
    val activeStatuses = setOf("starting", "ready", "busy")

    /** Builds the backend request for a model call. The model can't approve, grant or close sessions through extra fields. */
    fun requestBody(args: JsonObject, operationId: String): JsonObject {
        require(args.keys.all { it in modelFields }) { "Unsupported browser field. Approval is only available on the Orbit browser card." }
        val operation = (args["operation"] as? JsonPrimitive)?.contentOrNull
        require(operation in operations) { "Unsupported browser operation." }
        return buildJsonObject {
            put("operationId", operationId)
            modelFields.forEach { key -> args[key]?.takeIf { it !is JsonNull && !(it is JsonPrimitive && it.isString && it.content.isEmpty()) }?.let { put(key, it) } }
        }
    }

    fun text(value: JsonObject, key: String): String? = (value[key] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull

    fun describe(action: JsonObject): String {
        val target = text(action, "element") ?: text(action, "requestedElement")?.takeIf { it.isNotBlank() } ?: "the page"
        return when (text(action, "tool")) {
            "type" -> "Type “${text(action, "text") ?: ""}” into $target" + if ((action["submit"] as? JsonPrimitive)?.booleanOrNull == true) " and submit" else ""
            "select" -> "Select ${(action["values"] as? JsonArray)?.joinToString(", ") { "“${it.jsonPrimitive.content}”" } ?: ""} in $target"
            "press" -> "Press ${text(action, "key")}"
            "attach" -> "Attach your file “${text(action, "fileName") ?: text(action, "text") ?: ""}” with $target"
            "dialog" -> "The page asks: " + (text(action, "element") ?: "").replace(Regex("^\\w+ dialog: "), "") + (text(action, "text")?.let { " · answer “$it”" } ?: "")
            else -> "Click $target"
        }
    }

    fun label(status: String?): String = labels[when (status) { "failed" -> "failed_action"; "expired" -> "expired_action"; else -> status }] ?: status ?: ""

    fun safeWebUrl(raw: String?): String? = runCatching {
        val url = URI(raw ?: return null)
        raw.takeIf { url.scheme in listOf("http", "https") && !url.host.isNullOrBlank() && url.userInfo == null }
    }.getOrNull()

    fun session(state: JsonObject): JsonObject? = (state["session"] as? JsonObject)?.takeIf { text(it, "status") != null }
    fun actions(state: JsonObject): List<JsonObject> = (state["actions"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
    fun pending(state: JsonObject) = actions(state).filter { text(it, "status") == "pending_approval" }
    fun needsFastPolling(state: JsonObject) = session(state)?.let { text(it, "status") == "busy" } == true || actions(state).any { text(it, "status") in listOf("pending_approval", "executing") }
}
