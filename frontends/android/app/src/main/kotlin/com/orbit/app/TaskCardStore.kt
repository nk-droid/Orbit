package com.orbit.app

import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.UUID
import org.json.JSONObject
import kotlinx.serialization.json.*

data class OrbitTaskCard(
    val id: String, val kind: String, val title: String, val body: String = "",
    val items: List<String> = emptyList(), val checked: Set<Int> = emptySet(), val reminderIds: List<String> = emptyList(),
    val chart: OrbitChart? = null,
    val minimized: Boolean = false,
    val workspace: JSONObject? = null,
    val status: String? = null, val nextOffset: Int? = null, val includeHistory: Boolean = false,
    val workflowRef: String? = null, val taskRef: String? = null, val data: JsonObject? = null,
    val chromeSubmitted: Boolean = false,
    val notion: JsonObject? = null,
    val github: JsonObject? = null,
)

/** Settings for card management, read from shared/config/card-tool.json. */
object CardTool {
    private val manage: JsonObject = Json.parseToJsonElement(BuildConfig.CARD_TOOL).jsonObject.getValue("manageCards").jsonObject
    val name: String = manage.getValue("name").jsonPrimitive.content
    val description: String = manage.getValue("description").jsonPrimitive.content
    val instruction: String = manage.getValue("instruction").jsonPrimitive.content
    val actions: List<String> = manage.getValue("actions").jsonArray.map { it.jsonPrimitive.content }
    val maxItem: Int = manage.getValue("maxItem").jsonPrimitive.int
    val reasons: Map<String, String> = manage.getValue("reasons").jsonObject.mapValues { it.value.jsonPrimitive.content }
    val attentionRules: Map<String, Any> = manage.getValue("attention").jsonObject.mapValues { (_, rule) -> if (rule is JsonArray) rule.map { it.jsonPrimitive.content } else rule.jsonPrimitive.content }
}

/** Zero-based index for a 1-based `item` argument of manage_cards check/uncheck, or null when it is missing, not a whole number, or outside 1..min(count, maxItem). */
fun checklistIndex(item: Any?, count: Int, max: Int = CardTool.maxItem): Int? {
    val number = (item as? Int) ?: (item as? Long)?.takeIf { it in 1..max.toLong() }?.toInt() ?: return null
    return if (number in 1..minOf(count, max)) number - 1 else null
}

/** What the deck UI needs besides the cards: the maximized card, the pending undo and the last notice. */
data class DeckNotice(val undoTitle: String? = null, val undoCount: Int = 0, val text: String = "")

class TaskCardStore : NotionCards, GitHubCards {
    var cards by mutableStateOf<List<OrbitTaskCard>>(emptyList()); private set
    var maximizedId by mutableStateOf<String?>(null); private set
    var notice by mutableStateOf(DeckNotice()); private set
    private val deck = CardDeck()
    private val layout = CardLayout()
    /** Where each visible card sits on the stage (spec: card-layout). */
    var layoutState by mutableStateOf(layout.state()); private set
    private val payloads = mutableMapOf<String, OrbitTaskCard>()
    /** Opaque per-workspace IDs for the assistant, so it never sees or guesses internal card IDs. */
    private val handles = mutableMapOf<String, String>()
    private val handler = Handler(Looper.getMainLooper())
    private var undoExpiry: Runnable? = null
    val visible get() = cards.filter { !it.minimized }
    fun needsAttention(card: OrbitTaskCard) = CardRules.needsAttention(CardTool.attentionRules, card.kind, card.workspace?.optString("status")?.takeIf { it.isNotEmpty() } ?: card.status, card.chromeSubmitted)
    private fun entry(card: OrbitTaskCard) = DeckCard(card.id, needsAttention(card), card.kind !in listOf("note", "checklist", "chart"))

    /** Keeps the layout in step with the deck: minimized and closed cards leave the stage, restored cards come back as the newest. */
    private fun syncLayout() {
        val visible = cards.filter { !it.minimized }
        val ids = visible.map { it.id }.toSet()
        layout.ids().filter { it !in ids }.forEach(layout::remove)
        for (card in visible) if (layout.has(card.id)) layout.setAttention(card.id, needsAttention(card)) else layout.add(card.id, needsAttention(card))
        layout.maximize(deck.maximized)
        layoutState = layout.state()
    }
    /** Called by the stage when its size changes (dp). */
    fun setStage(width: Int, height: Int) { if (width == layout.w && height == layout.h) return; layout.resize(width, height); layoutState = layout.state() }
    /** Pressing a card brings it to the front (no-op when it already is). */
    fun raise(id: String) { if (!layout.has(id) || layoutState.placements.lastOrNull()?.id == id) return; layout.raise(id); layoutState = layout.state() }
    /** A card dropped at stage position (x, y) in dp stays there and comes to the front. The Android stage has no drag gesture yet; this keeps the store in step with web and macOS. */
    fun move(id: String, x: Double, y: Double) { if (!layout.has(id)) return; layout.move(id, x, y); layoutState = layout.state() }
    private fun publish(text: String = notice.text) {
        cards = deck.items.mapNotNull { item -> payloads[item.id]?.copy(minimized = item.minimized) }
        syncLayout()
        maximizedId = deck.maximized
        val undo = deck.undoEntry
        notice = DeckNotice(undo?.entries?.firstOrNull()?.first?.id?.let { payloads[it]?.title }, undo?.entries?.size ?: 0, text)
    }
    private fun upsert(card: OrbitTaskCard, explicit: Boolean = false): DeckResult {
        payloads[card.id] = card
        val known = deck.items.any { it.id == card.id }
        val result = deck.add(entry(card), explicit)
        if (known && explicit && layout.has(card.id)) layout.raise(card.id) // an explicit show brings a visible card forward
        if (result.result == "full" || result.result == "suppressed") payloads.remove(card.id)
        publish(notice.text)
        return result
    }
    private fun armUndo() {
        undoExpiry?.let(handler::removeCallbacks); undoExpiry = null
        if (deck.undoEntry != null) undoExpiry = Runnable { deck.expireUndo(); publish() }.also { handler.postDelayed(it, CardRules.UNDO_SECONDS * 1000) }
    }
    private fun guard(id: String, explicit: Boolean) = !explicit && (id in deck.suppressed || cards.none { it.id == id })

    // ----- user controls -----
    fun minimize(id: String) { deck.minimize(id); publish() }
    fun restore(id: String) { deck.restore(id); publish() }
    fun maximize(id: String) { deck.maximize(id); publish() }
    fun unmaximize() { deck.unmaximize(); publish() }
    fun dismiss(id: String, by: CloseBy = CloseBy.User): DeckResult { val result = deck.close(id, by); armUndo(); publish(""); return result }
    fun closeAll(by: CloseBy = CloseBy.User): DeckResult {
        val result = deck.closeAll(by); armUndo()
        publish(if (result.remaining > 0) "${result.remaining} card${if (result.remaining == 1) "" else "s"} still need${if (result.remaining == 1) "s" else ""} you." else "")
        return result
    }
    fun minimizeAll() { deck.minimizeAll(); publish() }
    fun restoreAll() { deck.restoreAll(); publish() }
    fun undo(by: CloseBy = CloseBy.User): DeckResult { val result = deck.undo(by); undoExpiry?.let(handler::removeCallbacks); publish(""); return result }
    fun clearNotice() = publish("")
    /** Account change or sign-out: forget everything. Trusted cards stay suppressed so late background updates can't resurrect them. */
    fun clear() {
        undoExpiry?.let(handler::removeCallbacks)
        val trusted = cards.filter { it.kind !in listOf("note", "checklist", "chart") }.map { it.id }
        deck.reset(); deck.suppressed.addAll(trusted) // stale background updates must not bring them back
        payloads.clear(); handles.clear(); publish("")
    }
    fun toggle(id: String, index: Int) {
        val card = cards.find { it.id == id }?.takeIf { it.kind == "checklist" && index in it.items.indices } ?: return
        upsert(card.copy(checked = if (index in card.checked) card.checked - index else card.checked + index))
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
        check(upsert(OrbitTaskCard(id, kind!!, title, body, items, chart = chart)).result != "full") { "The screen has 16 cards, the most it can show. Tell the user how many cards were shown and ask whether to close some; close cards only if the user asks." }
        JSONObject().put("status", "displayed").put("cardId", id).put("localOnly", true).put("externalActionExecuted", false)
    } catch (cause: Exception) { JSONObject().put("status", "error").put("error", cause.message ?: "Invalid card.") }
    fun recordWorkspace(result: JSONObject, explicit: Boolean = true) {
        if (result.has("connections")) {
            val id = "google-accounts"
            if (guard(id, explicit)) return
            upsert(OrbitTaskCard(id, "google_accounts", "Google accounts"), explicit); return
        }
        val row = result.optJSONObject("action") ?: return
        if (!row.has("id") || !row.has("digest")) return
        val id = "workspace:" + row.getString("id")
        if (!explicit && id in deck.suppressed) return
        upsert(OrbitTaskCard(id, "workspace", if (row.optBoolean("readOnly")) "Google result" else "Google task", workspace = row), explicit)
    }
    private var notionCards = 0
    /** Notion cards, projected only from authenticated /api/notion responses; the model can't create these kinds (spec §9). Pending and unknown reviews need attention (card-tool.json), so Close all and the assistant leave them. */
    override fun recordNotion(result: JsonObject, explicit: Boolean) {
        val plan = NotionModel.cardPlan(result, explicit) ?: return
        val id = plan.id ?: "notion-card:${++notionCards}"
        if (plan.kind == "notion_accounts" && guard(id, explicit)) return
        if (plan.kind == "notion_review" && !explicit && id in deck.suppressed) return
        upsert(OrbitTaskCard(id, plan.kind, plan.title, status = plan.status, notion = plan.notion, data = plan.data), explicit)
    }
    /** The Pending changes card for an approval group of two or more (spec: parallel-tools §4.5). Projected by the runtime from the group; the assistant can't create or close it. */
    fun recordGroup(view: GroupView) {
        val id = "group:${view.id}"; val known = cards.any { it.id == id }
        if (view.entries.size < 2 && !known) return
        if (!known && id in deck.suppressed) return
        upsert(OrbitTaskCard(id, "pending_changes", "Pending changes", status = if (view.entries.any { it.state == "pending" }) "pending" else "done"), !known)
    }
    private var githubCards = 0
    /** GitHub cards, projected only from authenticated /api/github responses; the model can't create these kinds (spec §9). Pending and unknown reviews need attention (card-tool.json). */
    override fun recordGitHub(result: JsonObject, explicit: Boolean) {
        val plan = GitHubModel.cardPlan(result, explicit) ?: return
        val id = plan.id ?: "github-card:${++githubCards}"
        if (plan.kind == "github_accounts" && guard(id, explicit)) return
        if (plan.kind == "github_review" && !explicit && id in deck.suppressed) return
        upsert(OrbitTaskCard(id, plan.kind, plan.title, status = plan.status, github = plan.github, data = plan.data), explicit)
    }
    /** Projected only from authenticated /api/browser state; show_task_card can't create this kind. */
    fun recordBrowserSession(title: String, status: String, explicit: Boolean = false) {
        val id = "browser-session"
        if (guard(id, explicit)) return
        upsert(OrbitTaskCard(id, "browser_session", title.ifBlank { "Orbit browser" }, status = status), explicit)
    }
    /** Projected only from authenticated /api/workflows state; show_task_card can't create these kinds. */
    fun recordWorkflow(type: String, ref: String, title: String, status: String, explicit: Boolean = true) {
        val id = if (type == "list") "workflows" else "workflow-$type:$ref"
        if (guard(id, explicit)) return
        val kind = when (type) { "list" -> "workflows"; "draft" -> "workflow_draft"; else -> "workflow_run" }
        upsert(OrbitTaskCard(id, kind, title.take(120), status = status, workflowRef = ref), explicit)
    }
    /** Projected only from authenticated /api/tasks checkpoints; the assistant can't create this kind. */
    fun recordTask(task: JsonObject, explicit: Boolean = false) {
        val ref = TaskModel.text(task, "id") ?: return
        val id = "task:$ref"
        if (guard(id, explicit)) return
        upsert(OrbitTaskCard(id, "task", (TaskModel.text(task, "title") ?: "Task").take(120), status = TaskModel.text(task, "status"), taskRef = ref), explicit)
    }
    private var googleCards = 0
    /** Typed Google results (Maps, mail, chat). Projected only from authenticated backend responses; the assistant can't create these kinds. */
    /** Memory cards (offer, continue, saved, suggestion, learned, forgotten). Projected only from authenticated memory responses. */
    fun recordMemory(key: String, title: String, data: JsonObject = JsonObject(emptyMap())) {
        upsert(OrbitTaskCard("memory:$key", "memory", title.take(120), data = JsonObject(data + ("key" to JsonPrimitive(key)))), true)
    }
    /** A memory card's buttons were used: show the outcome on the card instead of closing it. */
    fun resolveMemory(key: String, outcome: String) {
        val card = cards.firstOrNull { it.id == "memory:$key" } ?: return
        upsert(card.copy(data = JsonObject((card.data ?: JsonObject(emptyMap())) + ("resolved" to JsonPrimitive(outcome)))))
    }
    fun recordGoogle(kind: String, title: String, data: JsonObject) { upsert(OrbitTaskCard("google:$kind:${++googleCards}", kind, title.take(120), data = data), true) }
    fun recordReminder(args: JSONObject, result: JSONObject, reminders: RemindersViewModel, explicit: Boolean = true) {
        if (args.optString("action") == "clock") return
        val status = result.optString("status")
        if (status == "error" || status == "conflict") {
            upsert(OrbitTaskCard("reminder-error", "result", "Reminder needs attention", result.optString("error", "Review the saved reminder before retrying."), status = status), explicit); return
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
                reminderIds = ids, status = if (complete) "synced" else "cache", nextOffset = offset?.takeIf { it >= 0 }, includeHistory = history), explicit)
        } else {
            val id = result.optJSONObject("reminder")?.optString("id")
            if (id != null && id in owned) {
                if (cards.any { it.id == "reminder-error" }) { deck.close("reminder-error", CloseBy.User); deck.expireUndo() }
                upsert(OrbitTaskCard("reminder:$id", "reminder", "Reminder", reminderIds = listOf(id), status = status), explicit)
            }
        }
    }

    // ----- the assistant's manage_cards tool -----
    private fun handle(id: String) = handles.getOrPut(id) { "c" + UUID.randomUUID().toString().replace("-", "").take(10) }
    private fun listing(): JSONObject {
        val rows = org.json.JSONArray()
        cards.asReversed().forEach { card ->
            rows.put(JSONObject().put("cardId", handle(card.id)).put("kind", card.kind).put("title", card.title)
                .put("view", if (maximizedId == card.id) "maximized" else if (card.minimized) "minimized" else "normal").put("needsAttention", needsAttention(card)))
        }
        return JSONObject().put("cards", rows).put("maximized", maximizedId?.let(::handle) ?: JSONObject.NULL).put("shelfCount", cards.count { it.minimized })
    }
    fun manage(args: JSONObject): JSONObject {
        fun done(value: JSONObject) = value.put("localOnly", true).put("externalActionExecuted", false)
        fun merged(value: JSONObject, extra: JSONObject): JSONObject { extra.keys().forEach { value.put(it, extra.get(it)) }; return value }
        val action = args.optString("action")
        if (args.keys().asSequence().any { it !in listOf("action", "cardId", "item") } || action !in CardTool.actions) return done(JSONObject().put("status", "error").put("error", "Unsupported card action or field."))
        when (action) {
            "list" -> return done(merged(JSONObject().put("status", "ok"), listing()))
            "unmaximize" -> { unmaximize(); return done(JSONObject().put("status", "ok")) }
            "minimize_all" -> { minimizeAll(); return done(merged(JSONObject().put("status", "ok"), listing())) }
            "restore_all" -> { restoreAll(); return done(merged(JSONObject().put("status", "ok"), listing())) }
            "close_all" -> { val result = closeAll(CloseBy.Model); return done(JSONObject().put("status", "ok").put("closed", result.closed).put("remaining", result.remaining).also { if (result.remaining > 0) it.put("note", "Cards that need the user stay until they handle them.") }) }
            "undo" -> return done(JSONObject().put("status", if (undo(CloseBy.Model).result == "restored") "ok" else "nothing"))
        }
        val id = handles.entries.firstOrNull { it.value == args.optString("cardId") }?.key
        val card = cards.firstOrNull { it.id == id } ?: return done(merged(JSONObject().put("status", "not_found").put("error", "That card isn’t on screen. Use the current list."), listing()))
        val attention = needsAttention(card)
        if (action == "check" || action == "uncheck") {
            if (card.kind != "checklist") return done(JSONObject().put("status", "error").put("error", "That card isn’t a checklist."))
            val index = checklistIndex(args.opt("item"), card.items.size)
            val item = index?.plus(1)
            if (index == null || item == null) return done(JSONObject().put("status", "error").put("error", "Give an item number from 1 to ${card.items.size} for this checklist."))
            val on = action == "check"
            if ((index in card.checked) != on) toggle(card.id, index)
            return done(JSONObject().put("status", "ok").put("cardId", args.optString("cardId")).put("item", item).put("checked", on))
        }
        if (action == "close") {
            if (dismiss(card.id, CloseBy.Model).result == "needs_user") return done(JSONObject().put("status", "needs_user").put("error", "This card is waiting for the user (${CardTool.reasons[card.kind] ?: "an action"}). Ask them to handle it on the card; closing it wouldn't cancel or complete anything."))
            return done(JSONObject().put("status", "ok").put("closed", card.title))
        }
        when (action) { "minimize" -> minimize(card.id); "restore" -> restore(card.id); else -> maximize(card.id) }
        return done(JSONObject().put("status", "ok").put("cardId", args.optString("cardId")).put("view", when (action) { "maximize" -> "maximized"; "minimize" -> "minimized"; else -> "normal" }).put("needsAttention", attention)
            .also { if (action == "minimize" && attention) it.put("note", "It is still waiting for the user on the In background shelf.") })
    }
}
