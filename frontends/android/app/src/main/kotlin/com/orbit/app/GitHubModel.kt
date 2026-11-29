package com.orbit.app
import kotlinx.serialization.json.*
import java.net.URI
/** One card the GitHub store asks the deck to show. `id` is null for read cards, which get a numbered id from the deck owner. */
data class GitHubCardPlan(val kind: String, val id: String?, val title: String, val status: String?, val github: JsonObject?, val data: JsonObject?)
/** What the model asked for, after the allowlist check. */
data class GitHubRequest(val operation: String, val connectionId: String?, val intent: String?, val params: JsonObject, val toolName: String?, val arguments: JsonObject, val taskId: String?)
/** A backend refusal. `code` is the backend's `detail.code` (for example `read_only_connection`); it is surfaced to the model and never retried. */
class GitHubException(val code: String?, message: String) : Exception(message)
/** Pure GitHub rules shared by the store, the cards and the JVM tests (spec: .kiro/specs/github-integration, §5, §7, §9). Config comes from shared/config/github-*.json. */
object GitHubModel {
    val tool: JsonObject = Json.parseToJsonElement(BuildConfig.GITHUB_TOOL).jsonObject
    val intents: JsonObject = Json.parseToJsonElement(BuildConfig.GITHUB_INTENTS).jsonObject
    private val policy: JsonObject = Json.parseToJsonElement(BuildConfig.GITHUB_TOOLS).jsonObject
    val labels: JsonObject = intents.getValue("labels").jsonObject
    val name: String = tool.getValue("name").jsonPrimitive.content
    val description: String = tool.getValue("description").jsonPrimitive.content
    val instruction: String = tool.getValue("instruction").jsonPrimitive.content
    val operations: List<String> = tool.getValue("operations").jsonArray.map { it.jsonPrimitive.content }
    val modelFields: List<String> = tool.getValue("modelFields").jsonArray.map { it.jsonPrimitive.content }
    val intentNames: List<String> = intents.getValue("intents").jsonObject.keys.toList()
    private val allowedHosts: List<String> = policy.getValue("allowedHosts").jsonArray.map { it.jsonPrimitive.content }
    /** Card wording. Every label on a GitHub card comes from here so all three clients say the same words. */
    fun label(key: String): String = text(labels, key) ?: key
    fun label(group: String, key: String): String? = text(labels[group], key)
    fun text(value: JsonElement?, key: String): String? = ((value as? JsonObject)?.get(key) as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull
    fun obj(value: JsonElement?, key: String): JsonObject? = (value as? JsonObject)?.get(key) as? JsonObject
    fun list(value: JsonElement?, key: String): List<JsonElement> = ((value as? JsonObject)?.get(key) as? JsonArray) ?: emptyList()
    /** Polling asks for status without installations; keep the last installation list per connection so the card doesn't lose it. */
    fun carryInstallations(previous: JsonObject?, fresh: JsonObject): JsonObject {
        val old = list(previous, "connections").mapNotNull { it as? JsonObject }.associate { (text(it, "id") ?: "") to it["installations"] }
        val merged = list(fresh, "connections").map { row ->
            val item = row as? JsonObject ?: return@map row
            val kept = old[text(item, "id") ?: ""]
            if (item["installations"] == null && kept != null) JsonObject(item + ("installations" to kept)) else item
        }
        return JsonObject(fresh + ("connections" to JsonArray(merged)))
    }
    fun flag(value: JsonElement?, key: String): Boolean = ((value as? JsonObject)?.get(key) as? JsonPrimitive)?.booleanOrNull == true
    /** Only https links on github.com that the backend returned; anything else isn't opened (spec G16). */
    fun safeGitHubURL(raw: String?): String? = runCatching {
        if (raw == null || raw.length > 2000 || raw.contains('\\')) return null
        val url = URI(raw.takeIf { UrlRules.safe(it) == it } ?: return null); val host = url.host?.lowercase() ?: return null
        raw.takeIf { url.scheme == "https" && host in allowedHosts && url.userInfo == null && url.port in listOf(-1, 443) }
    }.getOrNull()
    /** GitHub's authorization page; only https://github.com/login/oauth/authorize is opened. */
    fun safeAuthorizationURL(raw: String?): String? = runCatching {
        if (raw == null || raw.contains('\\')) return null
        val url = URI(raw.takeIf { UrlRules.safe(it) == it } ?: return null); val host = url.host?.lowercase() ?: return null
        raw.takeIf { url.scheme == "https" && host == "github.com" && url.path == "/login/oauth/authorize" && url.userInfo == null && url.port in listOf(-1, 443) }
    }.getOrNull()
    /** Refuses anything outside the shared allowlist before a request is made (spec Requirement 7.1). */
    fun checkModelArgs(args: JsonObject): GitHubRequest {
        val extra = args.keys.filter { it !in modelFields }
        require(extra.isEmpty()) { "Unsupported GitHub fields: ${extra.joinToString(", ")}. Approval is available only on the review card." }
        val operation = (args["operation"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: ""
        require(operation in operations) { "Unsupported GitHub operation. Approval is available only on the review card." }
        if (operation == "intent") require(text(args, "intent") in intentNames) { "Unknown GitHub intent. Use one of: " + intentNames.joinToString(", ") }
        fun json(key: String, limit: Int): JsonObject {
            val raw = args[key] ?: return JsonObject(emptyMap())
            require(raw is JsonPrimitive && raw.isString && raw.content.length <= limit) { "$key must be a JSON object string." }
            val parsed = runCatching { Json.parseToJsonElement(raw.content) }.getOrNull()
            require(parsed is JsonObject) { "$key must be a JSON object." }
            return parsed
        }
        for (key in listOf("connectionId", "toolName", "taskId", "intent")) args[key]?.let { require(it is JsonPrimitive && it.isString) { "$key must be text." } }
        return GitHubRequest(operation, text(args, "connectionId"), text(args, "intent"), json("paramsJson", 160000), text(args, "toolName"), json("argumentsJson", 64000), text(args, "taskId"))
    }
    /** What the card shows is what the backend returned; the model can't create these kinds. Returns null when the result has nothing to show. */
    fun cardPlan(result: JsonObject, explicit: Boolean): GitHubCardPlan? {
        if (result.containsKey("connections")) return GitHubCardPlan("github_accounts", "github-accounts", label("accountsTitle"), null, null, null)
        val row = obj(result, "action")
        if (row != null && text(row, "id") != null && text(row, "digest") != null && !flag(row, "readOnly")) {
            val status = text(row, "status")
            return GitHubCardPlan("github_review", "github:" + text(row, "id"), if (text(row, "tier") == "high") "GitHub change · confirm" else "GitHub change", status, row, null)
        }
        val card = obj(result, "card") ?: return null
        val kind = text(card, "kind")
        if (!explicit || kind !in listOf("github_list", "github_item", "github_code")) return null
        val number = (card["number"] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull?.takeIf { it.isNotEmpty() && it != "0" }
        val title = when (kind) {
            "github_list" -> text(card, "title")?.takeIf { it.isNotEmpty() } ?: when (text(card, "intent")) { "inbox" -> "GitHub · needs your attention"; "search" -> "GitHub search"; "my_prs" -> "Your pull requests"; else -> "Your issues" }
            "github_code" -> text(card, "title")?.takeIf { it.isNotEmpty() } ?: "GitHub file"
            else -> (text(card, "repo")?.takeIf { it.isNotEmpty() } ?: "GitHub") + (number?.let { " #$it" } ?: "")
        }
        val data = JsonObject(card + ("account" to (row?.get("account") ?: JsonNull)))
        return GitHubCardPlan(kind!!, null, TextRules.take(title, 120), null, null, data)
    }
    /** The model hears enough to talk about a prepared change, never a success and never the review itself. */
    fun modelView(value: JsonObject): JsonObject {
        val action = obj(value, "action")
        if (action == null || flag(action, "readOnly")) return value
        val pending = text(action, "status") == "pending"
        return buildJsonObject {
            put("status", if (pending) "review_required" else text(action, "status") ?: "unknown")
            put("taskId", text(action, "id")); put("tier", text(action, "tier")); put("summary", text(obj(action, "preview"), "summary"))
            if (pending) {
                put("reviewId", text(action, "id"))
                put("approvalPrompt", Confirmations.backendPrompt(action) ?: if (flag(action, "requiresTypedConfirmation")) Confirmations.prompt("typed", "text" to (text(action, "confirmationText") ?: "")) else Confirmations.single(text(obj(action, "preview"), "summary")))
                put("message", Confirmations.message)
            }
        }
    }
    /** Approve stays disabled until the exact text is typed (high tier only). */
    fun typedMatches(row: JsonObject, typed: String): Boolean = !flag(row, "requiresTypedConfirmation") || typed.trim() == (text(row, "confirmationText") ?: "").trim()
    /** A GitHub review as an approval-group member: a spoken or typed yes works; a change that needs the repository name has `confirmText` and only a typed message approves it. */
    fun member(row: JsonObject): GroupMember {
        val preview = obj(row, "preview"); val target = obj(preview, "target"); val repo = text(row, "repo")
        val line = if (target != null) "${repo ?: ""}#${(target["number"] as? JsonPrimitive)?.contentOrNull ?: ""} ${text(target, "title") ?: ""}".trim() else repo
        return GroupMember("github", text(row, "id") ?: "", text(preview, "summary")?.takeIf { it.isNotEmpty() } ?: "Change on GitHub.", listOfNotNull(line?.takeIf { it.isNotEmpty() }),
            voice = true, tap = !flag(row, "requiresTypedConfirmation"), expiresAt = (row["expiresAt"] as? JsonPrimitive)?.doubleOrNull,
            confirmText = if (flag(row, "requiresTypedConfirmation")) text(row, "confirmationText")?.takeIf { it.isNotBlank() } else null)
    }
    /** The body of POST /actions/{id}/approve: the digest the card displayed and, for high tier, what the user typed. */
    fun approveBody(row: JsonObject, typed: String?, via: String = "card"): JsonObject = buildJsonObject {
        put("digest", text(row, "digest") ?: ""); put("via", via)
        if (flag(row, "requiresTypedConfirmation")) put("typedConfirmation", typed ?: "")
    }
}
