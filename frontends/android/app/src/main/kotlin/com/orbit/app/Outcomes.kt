package com.orbit.app
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** What Orbit is told after the user answered a review. `speak`: Orbit says it aloud; otherwise it is only told. */
data class OutcomeNote(val text: String, val speak: Boolean)
/**
 * What happened to a review after the user answered (docs/features/confirmations.md). Mirrors frontends/web/src/lib/outcomes.ts.
 * The model only ever prepares a change, so without this it never learns of a tap on Approve or Reject and keeps asking about
 * changes the user already decided. One note per review, only for reviews asked about on this device, only when the outcome is
 * final. Notes are facts from the app; they carry no approval and can't cause one.
 */
class Outcomes {
    private val waiting = HashSet<String>()
    private val listeners = LinkedHashSet<(OutcomeNote) -> Unit>()
    fun subscribe(listener: (OutcomeNote) -> Unit): () -> Unit { synchronized(this) { listeners.add(listener) }; return { synchronized(this) { listeners.remove(listener) } } }
    @Synchronized fun track(source: String, id: String) { waiting.add("$source:$id") }
    @Synchronized fun asked(source: String, id: String) = "$source:$id" in waiting
    fun update(source: String, id: String, status: String, summary: String, message: String? = null) {
        val kind = FINAL[status] ?: return
        val copy = synchronized(this) { if (!waiting.remove("$source:$id")) return; listeners.toList() }
        val text = texts.getValue(kind).replace("{summary}", summary.trim()).replace("{message}", message.orEmpty().trim()).replace(Regex(" {2,}"), " ").trim()
        copy.forEach { it(OutcomeNote(TextRules.take(text, 1200), kind != "no" && kind != "expired")) }
    }
    companion object {
        private val FINAL = mapOf("succeeded" to "done", "sent" to "done", "failed" to "failed", "cancelled" to "no", "rejected" to "no", "undone" to "no", "expired" to "expired", "unknown" to "unknown")
        val texts: Map<String, String> = Confirmations.config.getValue("outcomes").jsonObject.mapValues { it.value.jsonPrimitive.content }
        const val MAX_MISSED = 10
    }
}
