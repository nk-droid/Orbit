package com.orbit.app

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.UUID
import org.json.JSONObject
import kotlinx.serialization.json.Json

data class OrbitTaskCard(
    val id: String, val kind: String, val title: String, val body: String = "",
    val items: List<String> = emptyList(), val checked: Set<Int> = emptySet(), val reminderIds: List<String> = emptyList(),
    val chart: OrbitChart? = null,
    val minimized: Boolean = false,
    val workspace: JSONObject? = null,
    val status: String? = null, val nextOffset: Int? = null, val includeHistory: Boolean = false,
)
class TaskCardStore {
    var cards by mutableStateOf<List<OrbitTaskCard>>(emptyList()); private set
    private val dismissed = mutableSetOf<String>()
    private fun upsert(card: OrbitTaskCard) { cards = (cards.filter { it.id != card.id } + card.copy(minimized = cards.find { it.id == card.id }?.minimized ?: card.minimized)).takeLast(8) }
    val visible get() = cards.filter { !it.minimized }
    fun minimize(id: String) { cards = cards.map { if (it.id == id) it.copy(minimized = true) else it } }
    fun restore(id: String) { val card = cards.find { it.id == id } ?: return; cards = cards.filter { it.id != id } + card.copy(minimized = false) }
    fun dismiss(id: String) { dismissed.add(id); cards = cards.filter { it.id != id } }
    fun clear() { dismissed.addAll(cards.map { it.id }); cards = emptyList() }
    fun toggle(id: String, index: Int) {
        cards = cards.map { if (it.id != id || it.kind != "checklist" || index !in it.items.indices) it else it.copy(checked = if (index in it.checked) it.checked - index else it.checked + index) }
    }
    fun present(args: JSONObject): JSONObject = try {
        check(args.keys().asSequence().all { it in listOf("kind", "title", "body", "items", "chart") }) { "Unsupported card field." }
        val kind = args.opt("kind") as? String
        check(kind in listOf("note", "checklist", "chart")) { "Choose a note, checklist, or chart card." }
        fun text(raw: Any?, max: Int): String {
            val value = (raw as? String)?.trim()
            check(value != null && value.isNotEmpty() && value.codePointCount(0, value.length) <= max) { "Card text is missing or too long." }
            return value
        }
        val title = text(args.opt("title"), 120); val body = text(args.opt("body"), 1200)
        check(!args.has("items") || args.optJSONArray("items") != null) { "Card items must be a text list." }
        val list = args.optJSONArray("items")
        val items = if (list == null) emptyList() else (0 until list.length()).map { text(list.get(it), 200) }
        check(items.size <= 12 && if (kind == "checklist") items.isNotEmpty() else items.isEmpty()) { "A checklist needs 1-12 items; a note has no checklist items." }
        check(kind == "chart" || !args.has("chart")) { "Only chart cards can include chart data." }
        val chart = if (kind == "chart") OrbitChart.parse(Json.parseToJsonElement(args.getJSONObject("chart").toString())) else null
        val id = UUID.randomUUID().toString()
        upsert(OrbitTaskCard(id, kind!!, title, body, items, chart = chart))
        JSONObject().put("status", "displayed").put("cardId", id).put("localOnly", true).put("externalActionExecuted", false)
    } catch (cause: Exception) { JSONObject().put("status", "error").put("error", cause.message ?: "Invalid card.") }
    fun recordWorkspace(result: JSONObject, explicit: Boolean = true) {
        if (result.has("connections")) {
            val id = "google-accounts"
            if (!explicit && (id in dismissed || cards.none { it.id == id })) return
            dismissed.remove(id); if (explicit) restore(id); upsert(OrbitTaskCard(id, "google_accounts", "Google accounts")); return
        }
        val row = result.optJSONObject("action") ?: return
        if (!row.has("id") || !row.has("digest")) return
        val id = "workspace:" + row.getString("id")
        if (!explicit && id in dismissed) return
        dismissed.remove(id); if (explicit) restore(id); upsert(OrbitTaskCard(id, "workspace", if (row.optBoolean("readOnly")) "Google result" else "Google task", workspace = row))
    }
    fun recordReminder(args: JSONObject, result: JSONObject, reminders: RemindersViewModel, explicit: Boolean = true) {
        if (args.optString("action") == "clock") return
        val status = result.optString("status")
        if (explicit) restore(if (status in listOf("error", "conflict")) "reminder-error" else if (args.optString("action") == "list") "reminder-list" else "reminder:" + (result.optJSONObject("reminder")?.optString("id") ?: ""))
        if (status == "error" || status == "conflict") {
            upsert(OrbitTaskCard("reminder-error", "result", "Reminder needs attention", result.optString("error", "Review the saved reminder before retrying."), status = status)); return
        }
        val owned = reminders.items.map { it.id }.toSet()
        val values = result.optJSONArray("items")
        if (args.optString("action") == "list" && values != null) {
            val ids = values.objects().map { it.optString("id") }.filter { it in owned }
            val complete = result.optBoolean("complete")
            val history = args.optBoolean("includeHistory")
            val offset = result.opt("nextOffset") as? Int
            upsert(OrbitTaskCard("reminder-list", "reminder_list", if (history) "Your reminders" else "Upcoming reminders",
                if (ids.isNotEmpty()) "${ids.size} reminder(s) on this page" else if (complete) "No reminders on this page." else "No reminders in this cached page.",
                reminderIds = ids, status = if (complete) "synced" else "cache", nextOffset = offset?.takeIf { it >= 0 }, includeHistory = history))
        } else {
            val id = result.optJSONObject("reminder")?.optString("id")
            if (id != null && id in owned) { dismiss("reminder-error"); upsert(OrbitTaskCard("reminder:$id", "reminder", "Reminder", reminderIds = listOf(id), status = status)) }
        }
    }
}
