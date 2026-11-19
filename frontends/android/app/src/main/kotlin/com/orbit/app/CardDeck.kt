package com.orbit.app

/** Pure card-deck rules (spec: .kiro/specs/card-controls/design.md §6), replayed from shared/fixtures/card-deck.json. */
object CardRules {
    const val SOFT_MAX = 8
    const val HARD_MAX = 16
    const val UNDO_SECONDS = 8L

    /** Whether a card's underlying task waits on the user. [rules] comes from card-tool.json `manageCards.attention`. */
    fun needsAttention(rules: Map<String, Any>, kind: String, status: String?, submitted: Boolean): Boolean {
        val rule = rules[kind] ?: return false
        return when (rule) {
            "unsubmitted" -> !submitted
            "unsaved" -> status != "saved"
            is Collection<*> -> status in rule
            else -> false
        }
    }
}

enum class CloseBy { User, Model }
data class DeckResult(val result: String, val evicted: List<String> = emptyList(), val closed: Int = 0, val remaining: Int = 0)
data class DeckCard(val id: String, val attention: Boolean, val trusted: Boolean, val minimized: Boolean = false)
data class DeckUndo(val by: CloseBy, val entries: List<Pair<DeckCard, Int>>, val maximized: String?)

/** The deck order and views; [T] payloads live in the store and are looked up by id. */
class CardDeck(val softMax: Int = CardRules.SOFT_MAX, val hardMax: Int = CardRules.HARD_MAX) {
    var items: List<DeckCard> = emptyList(); private set
    var maximized: String? = null; private set
    val suppressed = mutableSetOf<String>()
    var undoEntry: DeckUndo? = null; private set
    private fun index(id: String) = items.indexOfFirst { it.id == id }

    fun add(next: DeckCard, explicit: Boolean = false): DeckResult {
        val at = index(next.id)
        if (at >= 0) {
            items = items.toMutableList().also { it[at] = next.copy(minimized = items[at].minimized) }
            if (explicit) restore(next.id)
            return DeckResult("updated")
        }
        if (next.id in suppressed && !explicit) return DeckResult("suppressed")
        if (items.size >= hardMax && !next.trusted) return DeckResult("full")
        suppressed.remove(next.id)
        undoEntry = null // a new card changes positions, so an older close can't be undone
        items = items + next.copy(minimized = false)
        val evicted = mutableListOf<String>()
        while (items.size > softMax) {
            val victim = items.dropLast(1).firstOrNull { !it.attention && it.id != maximized } ?: break
            items = items - victim; evicted += victim.id
        }
        return DeckResult("added", evicted)
    }
    fun minimize(id: String): DeckResult {
        val at = index(id); if (at < 0) return DeckResult("not_found")
        items = items.toMutableList().also { it[at] = it[at].copy(minimized = true) }
        if (maximized == id) maximized = null
        return DeckResult("ok")
    }
    fun restore(id: String): DeckResult {
        val at = index(id); if (at < 0) return DeckResult("not_found")
        val card = items[at]; items = items.filterIndexed { i, _ -> i != at } + card.copy(minimized = false)
        return DeckResult("ok")
    }
    fun maximize(id: String): DeckResult {
        val at = index(id); if (at < 0) return DeckResult("not_found")
        items = items.toMutableList().also { it[at] = it[at].copy(minimized = false) }; maximized = id
        return DeckResult("ok")
    }
    fun unmaximize(): DeckResult { maximized = null; return DeckResult("ok") }
    private fun remove(ids: List<String>, by: CloseBy) {
        val wasMaximized = maximized?.takeIf { it in ids }
        val entries = ids.map { id -> items[index(id)] to index(id) }
        for ((card, _) in entries) {
            items = items.filter { it.id != card.id }
            if (card.trusted) suppressed += card.id
            if (maximized == card.id) maximized = null
        }
        if (entries.isNotEmpty()) undoEntry = DeckUndo(by, entries, wasMaximized)
    }
    fun close(id: String, by: CloseBy): DeckResult {
        val at = index(id); if (at < 0) return DeckResult("not_found")
        if (by == CloseBy.Model && items[at].attention) return DeckResult("needs_user")
        remove(listOf(id), by); return DeckResult("closed")
    }
    fun closeAll(by: CloseBy): DeckResult {
        val ids = items.filter { !it.attention }.map { it.id }
        remove(ids, by)
        return DeckResult("ok", closed = ids.size, remaining = items.size)
    }
    fun minimizeAll(): DeckResult { items = items.map { it.copy(minimized = true) }; maximized = null; return DeckResult("ok") }
    fun restoreAll(): DeckResult { items = items.map { it.copy(minimized = false) }; return DeckResult("ok") }
    fun undo(by: CloseBy): DeckResult {
        val entry = undoEntry
        if (entry == null || (by == CloseBy.Model && entry.by != CloseBy.Model)) return DeckResult("nothing")
        for ((card, at) in entry.entries.sortedBy { it.second }) {
            if (index(card.id) >= 0) continue
            suppressed.remove(card.id)
            items = items.toMutableList().also { it.add(minOf(at, it.size), card) }
        }
        if (entry.maximized != null && maximized == null && index(entry.maximized) >= 0) maximized = entry.maximized
        undoEntry = null
        return DeckResult("restored")
    }
    fun expireUndo(): DeckResult { undoEntry = null; return DeckResult("ok") }
    fun reset() { items = emptyList(); maximized = null; suppressed.clear(); undoEntry = null }
}
