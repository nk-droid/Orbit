package com.orbit.app
import androidx.compose.runtime.*
import kotlinx.serialization.json.*
import java.util.concurrent.atomic.AtomicInteger

/**
 * Card buttons, settings rows and toggles named in the user's own words (docs/features/confirmations.md, "Buttons and settings by
 * voice or typing"; shared/config/settings.json `controls`; vectors in shared/fixtures/voice-controls.json). The text is the user's
 * speech transcript or typed message only, never model output. Mirrors the web and macOS readers rule for rule.
 */
class VoiceControlRules(config: JsonObject) {
    val maxWords: Int = config.getValue("maxWords").jsonPrimitive.int
    val verbs: List<List<String>> = config.getValue("verbs").jsonArray.map { normalise(it.jsonPrimitive.content) }.sortedByDescending { it.size }
    val on: List<List<String>> = config.getValue("on").jsonArray.map { normalise(it.jsonPrimitive.content) }
    val off: List<List<String>> = config.getValue("off").jsonArray.map { normalise(it.jsonPrimitive.content) }
    val excluded: Set<String> = config.getValue("excluded").jsonArray.map { join(normalise(it.jsonPrimitive.content)) }.toSet()
    val confirm: Set<String> = config.getValue("confirm").jsonArray.map { join(normalise(it.jsonPrimitive.content)) }.toSet()
    private val replies: Map<String, String> = config.getValue("replies").jsonObject.mapValues { it.value.jsonPrimitive.content }
    fun reply(name: String, label: String): String = replies.getValue(name).replace("{label}", label)
    fun isExcluded(label: String) = join(normalise(label)) in excluded
    fun isConfirm(label: String) = join(normalise(label)) in confirm
    companion object {
        /** Lower case, curly apostrophes straightened, every other symbol (… ↗ ✦ × − and the like) a space. Same as the voiceApproval rule. */
        fun normalise(raw: String?): List<String> = (raw ?: "").lowercase().replace('’', '\'').replace(Regex("[^a-z0-9' ]"), " ").split(' ').filter { it.isNotEmpty() }
        fun join(words: List<String>) = words.joinToString(" ")
        val shared: VoiceControlRules by lazy { VoiceControlRules(Json.parseToJsonElement(BuildConfig.SETTINGS_TOOL).jsonObject.getValue("controls").jsonObject) }
    }
}

/**
 * One control a user could name. [kind] is "button" or "toggle". [run] receives the wanted value for a toggle (true = on) and returns
 * the stage notice to show: null means the default "{label}." reply, an empty string means it already posted its own.
 */
class VoiceControl(val id: String, val label: String, val kind: String = "button", val aliases: List<String> = emptyList(), val destructive: Boolean = false,
                   val checked: () -> Boolean? = { null }, val run: (Boolean?) -> String? = { null })

/** What a user's words decided: [Hit] (press, toggle or confirm-first) or [Ambiguous] (two or more controls carry the name). */
sealed class ControlMatch {
    /** [action] is "press", "toggle" or "confirm"; [value] is "on" or "off" for a toggle. */
    data class Hit(val control: VoiceControl, val action: String, val value: String? = null) : ControlMatch()
    data class Ambiguous(val label: String) : ControlMatch()
}

/** Pure matcher: shared/config/settings.json `controls`. null decides nothing, so the message just goes to the assistant. */
fun matchControl(text: String?, controls: List<VoiceControl>, rules: VoiceControlRules = VoiceControlRules.shared): ControlMatch? {
    var words = VoiceControlRules.normalise(text)
    if (words.size > 1 && words.first() == "please") words = words.drop(1)
    if (words.size > 1 && words.last() == "please") words = words.dropLast(1)
    if (words.isEmpty() || words.size > rules.maxWords) return null
    val live = controls.filter { !rules.isExcluded(it.label) }
    fun names(control: VoiceControl) = (listOf(control.label) + control.aliases).map { VoiceControlRules.join(VoiceControlRules.normalise(it)) }
    fun named(candidate: List<String>, kind: String): List<VoiceControl> { val name = VoiceControlRules.join(candidate); return if (name.isEmpty()) emptyList() else live.filter { it.kind == kind && name in names(it) } }
    fun starts(prefix: List<String>) = words.size > prefix.size && words.take(prefix.size) == prefix
    // A toggle command: "turn on|switch on|enable X", "turn off|switch off|disable X", or "turn X on|off".
    fun toggle(): ControlMatch? {
        var rest: List<String>? = null; var value = ""
        rules.on.firstOrNull { starts(it) }?.let { rest = words.drop(it.size); value = "on" }
        if (rest == null) rules.off.firstOrNull { starts(it) }?.let { rest = words.drop(it.size); value = "off" }
        if (rest == null && words.size > 2 && words.first() == "turn" && words.last() in listOf("on", "off")) { rest = words.drop(1).dropLast(1); value = words.last() }
        val found = rest?.let { named(it, "toggle") } ?: return null
        return when { found.size == 1 -> ControlMatch.Hit(found[0], "toggle", value); found.size > 1 -> ControlMatch.Ambiguous(found[0].label); else -> null }
    }
    toggle()?.let { return it }
    // A press: the whole text, then with one leading verb (and an optional "on" or "the") and one trailing "button" dropped.
    var stripped = words
    rules.verbs.firstOrNull { starts(it) }?.let { verb ->
        stripped = words.drop(verb.size)
        if (stripped.size > 1 && stripped.first() in listOf("on", "the")) stripped = stripped.drop(1)
    }
    if (stripped.size > 1 && stripped.last() == "button") stripped = stripped.dropLast(1)
    for (candidate in listOf(words, stripped).distinct()) {
        val found = named(candidate, "button")
        if (found.size > 1) return ControlMatch.Ambiguous(found[0].label)
        if (found.size == 1) { val control = found[0]; return ControlMatch.Hit(control, if (control.destructive || rules.isConfirm(control.label)) "confirm" else "press") }
    }
    return null
}

/**
 * The controls a user could name right now: every labelled control on screen (registered while composed, withdrawn when it leaves)
 * plus the settings of settings.json for this client, which are there even when not on screen. A visible control with the same
 * name as a setting stands in for it, so one name never counts twice.
 */
object VoiceControlRegistry {
    private val visible = mutableListOf<VoiceControl>()
    private val counter = AtomicInteger()
    /** Settings of settings.json for this client, mapped to their apply functions (set by the runtime). */
    @Volatile var settings: () -> List<VoiceControl> = { emptyList() }
    fun newId() = "control-${counter.incrementAndGet()}"
    /** Registers a control; the returned function withdraws it. */
    fun register(control: VoiceControl): () -> Unit { synchronized(visible) { visible.add(control) }; return { synchronized(visible) { visible.remove(control) } } }
    fun snapshot(): List<VoiceControl> = synchronized(visible) { visible.toList() }
    fun clear() = synchronized(visible) { visible.clear() }
    fun all(): List<VoiceControl> {
        val shown = snapshot()
        val names = shown.flatMap { control -> (listOf(control.label) + control.aliases).map { VoiceControlRules.join(VoiceControlRules.normalise(it)) } }.toSet()
        return shown + settings().filter { VoiceControlRules.join(VoiceControlRules.normalise(it.label)) !in names }
    }
    fun match(text: String?): ControlMatch? = matchControl(text, all())
}

/**
 * Runs what the user's words decided: a press or toggle runs at once, a destructive control asks first and runs only on the user's next
 * own yes (anything else cancels it), two controls with one name give the ambiguous reply. [execute] runs a control on the main thread
 * and returns the stage notice (null = the default "{label}." reply, empty = it posted its own).
 */
class VoiceControlRouter(private val controls: () -> List<VoiceControl> = { VoiceControlRegistry.all() }, private val rules: VoiceControlRules = VoiceControlRules.shared,
                         private val execute: (VoiceControl, Boolean?) -> String?) {
    /** A confirmation waiting for the user's next own words. */
    @Volatile var pending: VoiceControl? = null; private set
    /** The result of hearing words: a status line to show (or null) and whether the words were spent (a yes that ran the pending control). */
    class Heard(val notice: String?, val consumed: Boolean = false)
    private fun ran(control: VoiceControl, value: Boolean?): String? { val custom = execute(control, value); return if (custom == null) rules.reply("done", control.label) else custom.ifEmpty { null } }
    /** The words that follow a confirmation question: yes runs it (and is spent), anything else cancels it. null when nothing was pending. */
    fun answer(text: String?): Heard? {
        val control = pending ?: return null
        pending = null
        return if (VoiceApproval.decide(text) == "yes") Heard(ran(control, null), consumed = true) else Heard(rules.reply("cancelled", control.label))
    }
    /** New words: runs, asks or reports ambiguity. null decides nothing, so the message just goes to the assistant. */
    fun match(text: String?): Heard? = when (val found = matchControl(text, controls(), rules)) {
        null -> null
        is ControlMatch.Ambiguous -> Heard(rules.reply("ambiguous", found.label))
        is ControlMatch.Hit -> when (found.action) {
            "confirm" -> { pending = found.control; Heard(rules.reply("confirm", found.control.label)) }
            "toggle" -> Heard(ran(found.control, found.value == "on"))
            else -> Heard(ran(found.control, null))
        }
    }
    /** Both steps in order, for a caller with no approval group or card commands in between. */
    fun hear(text: String?): Heard? { val answered = answer(text); if (answered?.consumed == true) return answered; return match(text) ?: answered }
    fun clear() { pending = null }
}

/**
 * Names a control while this composable is shown and [enabled]; [run] always sees the latest state. A null [label] means the control
 * is not voice-controllable (the browser's 10-minute grant, anything typing into a password field). Excluded labels (Approve,
 * Reject, Send, …) are never matched, whatever is passed here.
 */
@Composable fun VoiceControlEntry(label: String?, enabled: Boolean = true, kind: String = "button", checked: Boolean? = null, aliases: List<String> = emptyList(), run: (Boolean?) -> Unit) {
    val latest by rememberUpdatedState(run)
    val state by rememberUpdatedState(checked)
    DisposableEffect(label, enabled, kind, aliases) {
        val off = if (label != null && label.isNotBlank() && enabled && !VoiceControlRules.shared.isExcluded(label)) VoiceControlRegistry.register(VoiceControl(VoiceControlRegistry.newId(), label, kind, aliases, checked = { state }, run = { value ->
            if (kind == "toggle" && value != null && value == state) null else { latest(value); null }
        })) else null
        onDispose { off?.invoke() }
    }
}
