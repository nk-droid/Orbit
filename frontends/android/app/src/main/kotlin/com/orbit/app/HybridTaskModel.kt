package com.orbit.app

import kotlinx.serialization.json.*

/**
 * Pure rules for the prefer-on-device runner (spec: .kiro/specs/hybrid-inference), shared with the JVM tests.
 * "local" means Gemini Nano through Firebase AI Logic (GeminiNano.ready); phones without it route to the cloud or refuse.
 * Never used for screen data: screen awareness stays local-only in LocalScreenModel.
 */
object HybridTaskModel {
    const val PLATFORM = "android"
    var settings: JsonObject = Json.parseToJsonElement(BuildConfig.HYBRID_TASKS).jsonObject
    fun task(name: String): JsonObject? = (settings["tasks"] as? JsonObject)?.get(name) as? JsonObject
    private fun strings(value: JsonElement?) = (value as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList()
    val framing get() = settings["framing"]?.jsonPrimitive?.contentOrNull.orEmpty()
    val settingLabel get() = settings["settingLabel"]?.jsonPrimitive?.contentOrNull ?: "Use the cloud when this device can't run it"
    val settingHelp get() = settings["settingHelp"]?.jsonPrimitive?.contentOrNull.orEmpty()
    fun label(source: String) = (settings["sourceLabels"] as? JsonObject)?.get(source)?.jsonPrimitive?.contentOrNull ?: source

    /** Where a task runs: "local", "cloud" or "refuse". Replayed from shared/fixtures/hybrid-routing.json. */
    fun route(name: String, platform: String, localReady: Boolean, chars: Int, fallback: Boolean): String {
        val task = task(name) ?: return "refuse"
        if (platform !in strings(task["platforms"])) return "refuse"
        if (platform in strings(task["local"]) && localReady && chars <= (task["localChars"]?.jsonPrimitive?.intOrNull ?: 0)) return "local"
        return if (task["cloudModel"] !is JsonNull && task["cloudModel"] != null && fallback) "cloud" else "refuse"
    }
    /** The inference mode for a route, named as on web: local prefers the device and may use the cloud only when allowed. */
    fun mode(route: String, cloudAllowed: Boolean): String = when {
        route == "cloud" -> "only_in_cloud"
        cloudAllowed -> "prefer_on_device"
        else -> "only_on_device"
    }
    fun framed(text: String) = "$framing\nBEGIN DATA\n$text\nEND DATA"

    /** Parses and limits a model's output, or returns null when it isn't usable. */
    fun check(name: String, text: String, validate: (JsonElement) -> Boolean = { true }): JsonElement? {
        val task = task(name) ?: return null
        if (task["output"]?.jsonPrimitive?.contentOrNull == "json") {
            val body = text.trim().let { raw -> val start = raw.indexOf('{'); val end = raw.lastIndexOf('}'); if (start in 0 until end) raw.substring(start, end + 1) else raw }
            val value = runCatching { Json.parseToJsonElement(body) }.getOrNull() as? JsonObject ?: return null
            return value.takeIf(validate)
        }
        val limit = task["maxChars"]?.jsonPrimitive?.intOrNull ?: 4000
        val value = text.trim().trim('"', '“', '”', '\'').let { TextRules.take(it, limit) }.trim()
        return JsonPrimitive(value).takeIf { value.isNotEmpty() && validate(it) }
    }
}
