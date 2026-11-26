package com.orbit.app
import kotlinx.serialization.json.*
/**
 * shared/config/confirmations.json, baked into the build (docs/features/confirmations.md): the review sources, the sentences
 * the assistant asks, the status replies and the card-command phrases. Mirrors the web and macOS readers.
 */
object Confirmations {
    val config: JsonObject = Json.parseToJsonElement(BuildConfig.CONFIRMATIONS).jsonObject
    private val sources: Map<String, String> = config.getValue("sources").jsonObject.mapValues { it.value.jsonPrimitive.content }
    private val prompts: Map<String, String> = config.getValue("prompts").jsonObject.mapValues { it.value.jsonPrimitive.content }
    private val replies: Map<String, String> = config.getValue("replies").jsonObject.mapValues { it.value.jsonPrimitive.content }
    /** What the assistant is told to do with an approvalPrompt. */
    val message: String = config.getValue("message").jsonPrimitive.content
    val phrases: Map<String, List<String>> = config.getValue("phrases").jsonObject.filterValues { it is JsonArray }.mapValues { entry -> entry.value.jsonArray.map { it.jsonPrimitive.content } }
    /** The default status line for the "Say yes or no" hint on cards that now accept a spoken or typed answer. */
    const val CARD_HINT = "Say yes or no, or use the buttons."
    fun sourceLabel(source: String): String = sources[source] ?: source
    /** A named prompt with {placeholders} filled; values are flattened to one line and clipped like the backend does. */
    fun prompt(name: String, vararg values: Pair<String, String>): String {
        var text = prompts.getValue(name)
        for ((key, value) in values) text = text.replace("{$key}", value.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ").take(200))
        return text
    }
    /** A summary ready to precede a question: one line, ending with a full stop. */
    fun sentence(text: String?): String { val line = (text ?: "").split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" "); return if (line.isEmpty() || line.last() in ".!?") line else "$line." }
    fun single(summary: String?): String = prompt("single", "summary" to sentence(summary))
    /** The status line for a hear() result that decided nothing: clarify, typed_needed or expired. `text` is the name to type. */
    fun reply(decision: String?, text: String? = null): String? = when (decision) {
        "clarify" -> replies["clarify"]
        "expired" -> replies["expired"]
        "typed_needed" -> replies["typedNeeded"]?.replace("{text}", text ?: "the name")
        else -> null
    }
    /** What a pending review adds to the model's copy of a tool result: the question to ask, and what to do with it. */
    fun modelFields(prompt: String?): Map<String, JsonElement> = mapOf("approvalPrompt" to JsonPrimitive(prompt), "message" to JsonPrimitive(message))
    /** The first non-empty string among the row's own `approvalPrompt` and its preview's (the backend writes it in either place). */
    fun backendPrompt(row: JsonObject?): String? = listOf(row?.get("approvalPrompt"), (row?.get("preview") as? JsonObject)?.get("approvalPrompt")).firstNotNullOfOrNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString && p.content.isNotBlank() }?.content }
}
