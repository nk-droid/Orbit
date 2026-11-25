package com.orbit.app
import kotlinx.serialization.json.*
import java.net.URI
/** One card the Notion store asks the deck to show. `id` is null for read cards, which get a numbered id from the deck owner. */
data class NotionCardPlan(val kind: String, val id: String?, val title: String, val status: String?, val notion: JsonObject?, val data: JsonObject?)
/** What the model asked for, after the allowlist check. */
data class NotionRequest(val operation: String, val connectionId: String?, val intent: String?, val params: JsonObject, val toolName: String?, val arguments: JsonObject, val taskId: String?)
/** A backend refusal. `code` is the backend's `detail.code` (for example `read_only_connection`); it is surfaced to the model and never retried. */
class NotionException(val code: String?, message: String) : Exception(message)
/** Pure Notion rules shared by the store, the cards and the JVM tests (spec: .kiro/specs/notion-integration, §5, §7, §9). Config comes from shared/config/notion-*.json. */
object NotionModel {
    val tool: JsonObject = Json.parseToJsonElement(BuildConfig.NOTION_TOOL).jsonObject
    val intents: JsonObject = Json.parseToJsonElement(BuildConfig.NOTION_INTENTS).jsonObject
    private val policy: JsonObject = Json.parseToJsonElement(BuildConfig.NOTION_TOOLS).jsonObject
    val labels: JsonObject = intents.getValue("labels").jsonObject
    val name: String = tool.getValue("name").jsonPrimitive.content
    val description: String = tool.getValue("description").jsonPrimitive.content
    val instruction: String = tool.getValue("instruction").jsonPrimitive.content
    val operations: List<String> = tool.getValue("operations").jsonArray.map { it.jsonPrimitive.content }
    val modelFields: List<String> = tool.getValue("modelFields").jsonArray.map { it.jsonPrimitive.content }
    val intentNames: List<String> = intents.getValue("intents").jsonObject.keys.toList()
    private val allowedHosts: List<String> = policy.getValue("allowedHosts").jsonArray.map { it.jsonPrimitive.content }
    /** Card wording. Every label on a Notion card comes from here so all three clients say the same words. */
    fun label(key: String): String = text(labels, key) ?: key
    fun label(group: String, key: String): String? = text(labels[group], key)
    fun text(value: JsonElement?, key: String): String? = ((value as? JsonObject)?.get(key) as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull
    fun obj(value: JsonElement?, key: String): JsonObject? = (value as? JsonObject)?.get(key) as? JsonObject
    fun list(value: JsonElement?, key: String): List<JsonElement> = ((value as? JsonObject)?.get(key) as? JsonArray) ?: emptyList()
    fun flag(value: JsonElement?, key: String): Boolean = ((value as? JsonObject)?.get(key) as? JsonPrimitive)?.booleanOrNull == true
    /** Only https links on Notion's own hosts that the backend returned; anything else isn't opened. */
    fun safeNotionURL(raw: String?): String? = runCatching {
        if (raw == null || raw.length > 2000) return null
        val url = URI(raw.takeIf { UrlRules.safe(it) == it } ?: return null); val host = url.host?.lowercase() ?: return null
        raw.takeIf { url.scheme == "https" && host in allowedHosts && url.userInfo == null && url.port in listOf(-1, 443) }
    }.getOrNull()
    /** The authorization page lives on the issuer Notion's metadata names; Orbit only opens https links on notion.com hosts. */
    fun safeAuthorizationURL(raw: String?): String? = runCatching {
        if (raw == null) return null
        val url = URI(raw.takeIf { UrlRules.safe(it) == it } ?: return null); val host = url.host?.lowercase() ?: return null
        raw.takeIf { url.scheme == "https" && (host == "mcp.notion.com" || host.endsWith(".notion.com")) && url.userInfo == null }
    }.getOrNull()
    /** Refuses anything outside the shared allowlist before a request is made (spec Requirement 7.1). */
    fun checkModelArgs(args: JsonObject): NotionRequest {
        val extra = args.keys.filter { it !in modelFields }
        require(extra.isEmpty()) { "Unsupported Notion fields: ${extra.joinToString(", ")}. Approval is available only on the review card." }
        val operation = (args["operation"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: ""
        require(operation in operations) { "Unsupported Notion operation. Approval is available only on the review card." }
        if (operation == "intent") require(text(args, "intent") in intentNames) { "Unknown Notion intent. Use one of: " + intentNames.joinToString(", ") }
        fun json(key: String, limit: Int): JsonObject {
            val raw = args[key] ?: return JsonObject(emptyMap())
            require(raw is JsonPrimitive && raw.isString && raw.content.length <= limit) { "$key must be a JSON object string." }
            val parsed = runCatching { Json.parseToJsonElement(raw.content) }.getOrNull()
            require(parsed is JsonObject) { "$key must be a JSON object." }
            return parsed
        }
        for (key in listOf("connectionId", "toolName", "taskId", "intent")) args[key]?.let { require(it is JsonPrimitive && it.isString) { "$key must be text." } }
        return NotionRequest(operation, text(args, "connectionId"), text(args, "intent"), json("paramsJson", 160000), text(args, "toolName"), json("argumentsJson", 64000), text(args, "taskId"))
    }
    /** What the card shows is what the backend returned; the model can't create these kinds. Returns null when the result has nothing to show. */
    fun cardPlan(result: JsonObject, explicit: Boolean): NotionCardPlan? {
        if (result.containsKey("connections")) return NotionCardPlan("notion_accounts", "notion-accounts", label("accountsTitle"), null, null, null)
        val row = obj(result, "action")
        if (row != null && text(row, "id") != null && text(row, "digest") != null && !flag(row, "readOnly")) {
            val status = text(row, "status")
            return NotionCardPlan("notion_review", "notion:" + text(row, "id"), if (text(row, "tier") == "high") "Notion change · confirm" else "Notion change", status, row, null)
        }
        val card = obj(result, "card") ?: return null
        val kind = text(card, "kind")
        if (!explicit || (kind != "notion_list" && kind != "notion_page" && kind != "notion_pages")) return null
        val title = if (kind == "notion_pages") "${label("pagesTitle")} (${list(card, "items").size})" else if (kind == "notion_page") text(card, "title") ?: "Notion page" else when (text(card, "intent")) { "recent" -> "Recent Notion pages"; "all_pages" -> label("allPagesTitle"); "query_database" -> "Notion database"; else -> "Notion search" }
        val data = JsonObject(card + (("workspace" to (row?.get("workspace") ?: JsonNull))))
        return NotionCardPlan(kind!!, null, TextRules.take(title, 120), null, null, data)
    }
    /** A Notion review as an approval-group member: a spoken yes or no and a tap both work for every tier. */
    fun member(row: JsonObject): GroupMember = GroupMember(
        "notion", text(row, "id") ?: "", text(obj(row, "preview"), "summary")?.takeIf { it.isNotEmpty() } ?: "Change in Notion.",
        list(obj(row, "preview"), "targets").mapNotNull { text(it, "title") }, voice = true, tap = true, expiresAt = (row["expiresAt"] as? JsonPrimitive)?.doubleOrNull)
    /** The model hears enough to talk about a prepared change, never a success and never the review itself. */
    fun modelView(value: JsonObject): JsonObject {
        val action = obj(value, "action")
        if (action == null || flag(action, "readOnly")) return value
        val pending = text(action, "status") == "pending"
        return buildJsonObject {
            put("status", if (pending) "review_required" else text(action, "status") ?: "unknown")
            put("taskId", text(action, "id")); put("tier", text(action, "tier")); put("summary", text(obj(action, "preview"), "summary"))
            if (pending) {
                put("approvalPrompt", text(action, "approvalPrompt"))
                put("message", "Ask the user the approvalPrompt now, then stop. Orbit hears their own yes or no (spoken or typed) and approves or rejects it; the card has buttons too. Nothing changes in Notion before that.")
            }
        }
    }
    fun pathText(value: JsonElement?): String = when (value) { is JsonArray -> value.joinToString(" › ") { (it as? JsonPrimitive)?.contentOrNull ?: "" }; is JsonPrimitive -> value.contentOrNull ?: ""; else -> "" }
    /** The body of POST /actions/{id}/approve: the digest the card displayed and how the user answered ("card", "voice" or "typed"). */
    fun approveBody(row: JsonObject, via: String): JsonObject = buildJsonObject { put("digest", text(row, "digest") ?: ""); put("via", via) }
}
