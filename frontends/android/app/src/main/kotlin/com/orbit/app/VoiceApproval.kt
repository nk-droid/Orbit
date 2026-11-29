package com.orbit.app
import kotlinx.serialization.json.*
/**
 * The user's own short yes or no to the assistant's approval question (spec: notion-integration §7.5), from their speech
 * transcript or typed message only, never the model's words or tool output. Mirrors frontends/web/src/lib/voice-approval.ts;
 * same rule on every client: shared/fixtures/voice-approval.json.
 */
object VoiceApproval {
    private val rules: JsonObject = NotionModel.intents.getValue("voiceApproval").jsonObject
    val maxWords: Int = rules.getValue("maxWords").jsonPrimitive.int
    private val yes: List<String> = rules.getValue("yes").jsonArray.map { it.jsonPrimitive.content }
    private val no: List<String> = rules.getValue("no").jsonArray.map { it.jsonPrimitive.content }
    private val filler: List<String> = rules.getValue("filler").jsonArray.map { it.jsonPrimitive.content }
    /** "yes", "no", or null when the text decides nothing. Negation wins. */
    fun decide(raw: String?): String? {
        if (raw == null) return null
        val words = raw.lowercase().replace('’', '\'').replace(Regex("[^a-z0-9' ]"), " ").split(' ').filter { it.isNotEmpty() }
        if (words.isEmpty() || words.size > maxWords) return null
        val padded = " " + words.joinToString(" ") + " "
        if (no.any { padded.contains(" $it ") }) return "no"
        return if (wholeYes(words)) "yes" else null
    }
    /** A yes must be the whole message: yes phrases and fillers only, with at least one yes. "yes but change the time" decides nothing. */
    private fun wholeYes(words: List<String>): Boolean {
        val reached = arrayOfNulls<Boolean>(words.size + 1) // position → whether a yes phrase was used to get there
        reached[0] = false
        for (at in words.indices) {
            val before = reached[at] ?: continue
            for ((phrases, isYes) in listOf(yes to true, filler to false)) for (phrase in phrases) {
                val parts = phrase.split(' '); val end = at + parts.size
                if (end <= words.size && words.subList(at, end) == parts) reached[end] = reached[end] == true || isYes || before
            }
        }
        return reached[words.size] == true
    }
}
/** Card commands (confirmations.json `phrases`): the whole message, normalised like the voiceApproval rule, with one leading or trailing "please" ignored. */
fun cardCommand(raw: String?): String? {
    if (raw == null) return null
    var words = raw.lowercase().replace('’', '\'').replace(Regex("[^a-z0-9' ]"), " ").split(' ').filter { it.isNotEmpty() }
    if (words.size > 1 && words.first() == "please") words = words.drop(1) else if (words.size > 1 && words.last() == "please") words = words.dropLast(1)
    if (words.isEmpty()) return null
    val text = words.joinToString(" ")
    return Confirmations.phrases.entries.firstOrNull { entry -> text in entry.value }?.key
}
/**
 * Collects the user's own speech transcript for one turn and hands it over once the turn's words are complete (the model
 * starts answering, calls a tool, or the turn ends). Only input transcription and typed messages go in; model output never does.
 */
class UserAnswer(private val hear: suspend (text: String, via: String) -> String?) {
    private var heard = ""
    fun speech(chunk: String) { heard += chunk }
    suspend fun boundary() { val text = heard.trim(); heard = ""; if (text.isNotEmpty()) runCatching { hear(text, "voice") } }
    /** "yes" or "no" when the typed message decided a review, otherwise another [ApprovalGroup.hear] result or null. */
    suspend fun typed(text: String): String? { heard = ""; return runCatching { hear(text, "typed") }.getOrNull() }
    fun reset() { heard = "" }
}
