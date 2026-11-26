package com.orbit.app
import kotlinx.serialization.json.*
/** A review a store prepared: its approval-group member, and what the model's copy of the tool result gains (reviewId, approvalPrompt, message). */
class PreparedReview(val member: GroupMember, prompt: String) {
    val fields: Map<String, JsonElement> = mapOf("reviewId" to JsonPrimitive(member.id)) + Confirmations.modelFields(prompt)
    fun applyTo(result: JsonObject): JsonObject = JsonObject(result + fields)
}
/**
 * Pure builders for the reviews that join the approval group (docs/features/confirmations.md): one per kind, so the stores stay thin
 * and the JVM tests can check each member and its question without a network. Google, GitHub and Notion build theirs in their models.
 */
object ConfirmationReviews {
    private fun text(value: JsonObject?, key: String): String? = (value?.get(key) as? JsonPrimitive)?.takeIf { it.isString && it.content.isNotEmpty() }?.content
    /** An Orbit browser action (click, type, select, press) or page dialog the user must accept: a tool result with status approval_required. */
    fun browserAction(result: JsonObject): PreparedReview? {
        val action = result["action"] as? JsonObject ?: return null
        if (text(result, "status") != "approval_required" || text(action, "status") != "pending_approval") return null
        val id = text(action, "id") ?: return null
        val summary = BrowserSessionModel.describe(action)
        val member = GroupMember("browser", id, summary, listOfNotNull(text(action, "origin") ?: text(action, "url")), voice = true, tap = true, expiresAt = (action["expiresAt"] as? JsonPrimitive)?.doubleOrNull)
        return PreparedReview(member, Confirmations.backendPrompt(result) ?: Confirmations.backendPrompt(action) ?: Confirmations.single(summary))
    }
    /** The model asked to see the browser (status permission_required): a yes lets Orbit see this session's screenshots. Not the 10-minute site grant. */
    fun browserScreenshots(result: JsonObject, sessionId: String?): PreparedReview? {
        if (text(result, "status") != "permission_required" || sessionId == null) return null
        return PreparedReview(GroupMember("browser", BrowserSessionStore.SCREENSHOTS + sessionId, "Let Orbit see the Orbit browser.", emptyList(), voice = true, tap = true),
            Confirmations.backendPrompt(result) ?: Confirmations.prompt("browserScreenshots"))
    }
    /** A saved-workflow draft with no problems: a yes saves it, a no discards it. */
    fun workflowDraft(draft: JsonObject): PreparedReview? {
        val id = text(draft, "id") ?: return null
        if (!(draft["errors"] as? JsonArray).isNullOrEmpty()) return null
        val name = text(draft["definition"] as? JsonObject, "name") ?: "workflow"
        return PreparedReview(GroupMember("workflow", id, "Save a workflow.", listOf(name), voice = true, tap = true), Confirmations.backendPrompt(draft) ?: Confirmations.prompt("workflowSave", "name" to name))
    }
    /** A reminder plan waiting for approval. */
    fun taskPlan(task: JsonObject): PreparedReview? {
        if (text(task, "status") != "awaiting_approval") return null
        val id = text(task, "id") ?: return null; val title = text(task, "title") ?: "your plan"
        return PreparedReview(GroupMember("tasks", id, "Approve the reminder plan.", listOf(title), voice = true, tap = true), Confirmations.single("Approve the reminder plan “$title”."))
    }
    /** A memory suggestion: yes saves it, no dismisses it. */
    fun memorySuggestion(memory: JsonObject): PreparedReview? {
        val id = text(memory, "id") ?: return null; val fact = text(memory, "text") ?: ""
        return PreparedReview(GroupMember("memory", id, "Remember a fact.", listOf(fact), voice = true, tap = true), Confirmations.prompt("memory", "fact" to fact))
    }
    /** Screen access for this session. The OS picker still needs a tap after the yes. */
    fun screen(requestId: String, expiresAtSeconds: Double): PreparedReview =
        PreparedReview(GroupMember("screen", requestId, "Look at your screen.", emptyList(), voice = true, tap = true, expiresAt = expiresAtSeconds), Confirmations.prompt("screen"))
}
