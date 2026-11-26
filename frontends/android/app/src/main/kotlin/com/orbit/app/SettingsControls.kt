package com.orbit.app
import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

/** shared/config/settings.json, baked into the build: the `orbit_settings` tool, its prompts and replies, and the settings list. */
object SettingsModel {
    class Setting(val id: String, val label: String, val aliases: List<String>, val type: String, val clients: List<String>, val needs: String, val destructive: Boolean, val requires: String?) {
        val toggle get() = type == "toggle"
    }
    val config: JsonObject by lazy { Json.parseToJsonElement(BuildConfig.SETTINGS_TOOL).jsonObject }
    private fun str(key: String) = config.getValue(key).jsonPrimitive.content
    private fun strings(key: String) = config.getValue(key).jsonArray.map { it.jsonPrimitive.content }
    val name: String get() = str("name")
    val description: String get() = str("description")
    val instruction: String get() = str("instruction")
    val operations: List<String> get() = strings("operations")
    val panels: List<String> get() = strings("panels")
    val modelFields: List<String> get() = strings("modelFields")
    val settingIdLimit: Int get() = config.getValue("limits").jsonObject.getValue("settingId").jsonPrimitive.int
    private val prompts get() = config.getValue("prompts").jsonObject
    private val replies get() = config.getValue("replies").jsonObject
    val all: List<Setting> by lazy {
        config.getValue("settings").jsonArray.map { row ->
            val value = row.jsonObject
            Setting(value.getValue("id").jsonPrimitive.content, value.getValue("label").jsonPrimitive.content, (value["aliases"] as? JsonArray).orEmpty().map { it.jsonPrimitive.content },
                value.getValue("type").jsonPrimitive.content, value.getValue("clients").jsonArray.map { it.jsonPrimitive.content }, value.getValue("needs").jsonPrimitive.content,
                value["destructive"]?.jsonPrimitive?.booleanOrNull == true, (value["requires"] as? JsonPrimitive)?.contentOrNull)
        }
    }
    /** The settings this client has (clients lists "android"). */
    val here: List<Setting> get() = all.filter { "android" in it.clients }
    fun find(id: String): Setting? = all.firstOrNull { it.id == id }
    /** The question the assistant asks for a prepared change: on, off, action or destructive. */
    fun prompt(setting: Setting, value: Boolean?): String {
        val key = if (setting.destructive) "destructive" else if (setting.toggle) (if (value == true) "on" else "off") else "action"
        return prompts.getValue(key).jsonPrimitive.content.replace("{label}", setting.label)
    }
    fun reply(name: String, setting: Setting, value: Boolean? = null, reason: String = ""): String =
        replies.getValue(name).jsonPrimitive.content.replace("{label}", setting.label).replace("{state}", if (value == true) "on" else "off").replace("{reason}", reason)
    /** `orbit_settings` takes only the shared model fields, and each operation only its own. Anything else is refused before anything runs. */
    fun checkArgs(keys: Set<String>, operation: String?) {
        require(operation in operations) { "Unsupported settings operation." }
        require(keys.all { it in modelFields }) { "Unsupported settings field." }
        val allowed = mapOf("list" to emptySet(), "open" to setOf("panel"), "prepare" to setOf("setting", "value"))[operation] ?: emptySet()
        require((keys - "operation").all { it in allowed }) { "Unsupported settings field." }
    }
}

/** How a setting change ended: applied, ran (an action), requires_tap (an OS dialog or sign-in page was started), unavailable or error. */
data class SettingOutcome(val status: String, val reason: String = "", val error: String = "") {
    companion object {
        val applied = SettingOutcome("applied"); val ran = SettingOutcome("ran")
        fun requiresTap(reason: String) = SettingOutcome("requires_tap", reason = reason)
        fun unavailable(reason: String = "") = SettingOutcome("unavailable", reason = reason)
        fun error(message: String) = SettingOutcome("error", error = message)
    }
}

/** What the settings tool and the registered settings controls need from the app: current values and the same apply functions the UI uses. */
interface SettingsHost {
    /** A toggle's current value, null for an action. */
    fun value(id: String): Boolean?
    /** Whether this device has the setting right now (signed in, server support). */
    fun available(id: String): Boolean
    /** Applies [value] (a toggle) or runs the action, through the function the settings screen calls. Runs on the main thread. */
    suspend fun apply(id: String, value: Boolean?): SettingOutcome
    fun open(panel: String): Boolean
}

/**
 * The `orbit_settings` tool (shared/config/settings.json): list, open a panel, and prepare a change. prepare never changes anything:
 * it returns a review that joins the approval group (source "settings"), and only the user's own yes, or a tap on Approve all, applies it
 * through the same function as the UI. The same apply path runs the settings named by voice (`controls`).
 */
class SettingsTool(private val host: () -> SettingsHost?, private val group: () -> ApprovalGroup?, private val scope: CoroutineScope,
                   private val main: CoroutineDispatcher = Dispatchers.Main.immediate, private val notify: (String) -> Unit = {}) {
    private class Pending(val setting: SettingsModel.Setting, val value: Boolean?)
    private val pending = ConcurrentHashMap<String, Pending>()
    private fun text(reason: String) = JSONObject().put("status", "error").put("error", reason)
    private fun requirementMessage(setting: SettingsModel.Setting): String? {
        val needed = setting.requires?.let { SettingsModel.find(it) } ?: return null
        return if (host()?.value(needed.id) == true) null else "Turn on ${needed.label} first."
    }
    /** null when the setting can be changed now; otherwise the reply that says why not. */
    private fun unavailable(setting: SettingsModel.Setting): String? {
        val current = host()
        if (current == null || "android" !in setting.clients || !current.available(setting.id)) return SettingsModel.reply("unavailable", setting)
        return requirementMessage(setting)
    }
    private fun describe(setting: SettingsModel.Setting, outcome: SettingOutcome, value: Boolean?): String = when (outcome.status) {
        "applied" -> SettingsModel.reply("applied", setting, value)
        "ran" -> SettingsModel.reply("ran", setting)
        "requires_tap" -> SettingsModel.reply("requiresTap", setting, reason = outcome.reason)
        "unavailable" -> outcome.reason.ifEmpty { SettingsModel.reply("unavailable", setting) }
        else -> outcome.error.ifEmpty { "${setting.label} could not be changed." }
    }
    private suspend fun run(setting: SettingsModel.Setting, value: Boolean?): SettingOutcome {
        val current = host() ?: return SettingOutcome.unavailable()
        if (setting.toggle && current.value(setting.id) == value) return SettingOutcome.applied
        return try { withContext(main) { current.apply(setting.id, value) } } catch (cancelled: CancellationException) { throw cancelled } catch (failure: Exception) { SettingOutcome.error(Plain.of(failure, "${setting.label} could not be changed.")) }
    }
    /** Applies a setting the user named (not through the model) and returns the status line. */
    suspend fun applyNamed(id: String, value: Boolean?): String {
        val setting = SettingsModel.find(id) ?: return "Unknown setting."
        unavailable(setting)?.let { return it }
        return describe(setting, run(setting, value), value)
    }
    /** The registered settings for this client, named by voice even when not on screen. Each runs through [applyNamed] and posts its own notice. */
    fun controls(): List<VoiceControl> = SettingsModel.here.map { setting ->
        VoiceControl("setting:${setting.id}", setting.label, if (setting.toggle) "toggle" else "button", setting.aliases, setting.destructive, { host()?.value(setting.id) }) { value ->
            scope.launch { notify(applyNamed(setting.id, value)) }; ""
        }
    }
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) {
            val change = pending.remove(member.id) ?: throw IllegalStateException("That change is no longer waiting. Ask me to prepare it again.")
            unavailable(change.setting)?.let { throw IllegalStateException(it) }
            val outcome = run(change.setting, change.value)
            notify(describe(change.setting, outcome, change.value))
            if (outcome.status == "error") throw IllegalStateException(outcome.error.ifEmpty { "${change.setting.label} could not be changed." })
        }
        override suspend fun reject(member: GroupMember, via: String) {
            val change = pending.remove(member.id) ?: return
            notify(VoiceControlRules.shared.reply("cancelled", change.setting.label))
        }
    }
    fun tool(args: JSONObject): JSONObject = try {
        val operation = args.optString("operation")
        SettingsModel.checkArgs(args.keys().asSequence().toSet(), operation)
        when (operation) {
            "list" -> list()
            "open" -> open(args.optString("panel"))
            else -> prepare(args.optString("setting"), if (args.has("value")) args.optString("value") else null)
        }
    } catch (failure: IllegalArgumentException) { text(failure.message ?: "Unsupported settings request.") }
    private fun list(): JSONObject {
        val current = host()
        val rows = JSONArray(SettingsModel.here.map { setting ->
            val value = if (setting.toggle) current?.value(setting.id)?.let { if (it) "on" else "off" } else null
            JSONObject().put("id", setting.id).put("label", setting.label).put("type", setting.type).put("value", value ?: JSONObject.NULL)
                .put("available", current != null && current.available(setting.id) && requirementMessage(setting) == null).put("needs", setting.needs).put("destructive", setting.destructive)
        })
        return JSONObject().put("status", "ok").put("settings", rows)
    }
    private fun open(panel: String): JSONObject {
        if (panel !in SettingsModel.panels) return text("Unknown panel. Use one of: ${SettingsModel.panels.joinToString(", ")}.")
        val shown = host()?.open(panel) == true
        return if (shown) JSONObject().put("status", "opened").put("panel", panel) else JSONObject().put("status", "unavailable").put("panel", panel).put("message", "That panel isn't available on this device right now.")
    }
    private fun prepare(id: String, raw: String?): JSONObject {
        if (id.isEmpty() || id.length > SettingsModel.settingIdLimit) return text("Say which setting. Call list for the ids.")
        val setting = SettingsModel.find(id) ?: return text("Unknown setting “${id.take(SettingsModel.settingIdLimit)}”. Call list for the ids.")
        val base = JSONObject().put("setting", setting.id).put("label", setting.label)
        if (setting.toggle && raw != "on" && raw != "off") return text("A toggle needs value on or off.")
        if (!setting.toggle && !raw.isNullOrEmpty()) return text("${setting.label} is an action; leave value out.")
        val value = if (setting.toggle) raw == "on" else null
        unavailable(setting)?.let { return base.put("status", "unavailable").put("message", it) }
        if (setting.toggle && host()?.value(setting.id) == value) return base.put("status", "unchanged").put("value", raw).put("message", "${setting.label} is already $raw.")
        val shared = group() ?: return text("Sign in to change settings.")
        val review = PreparedReview(GroupMember("settings", "settings-${UUID.randomUUID()}", (if (setting.toggle) "Turn ${if (value == true) "on" else "off"} ${setting.label}." else "${setting.label}."), emptyList(), voice = true, tap = true), SettingsModel.prompt(setting, value))
        if (pending.size >= ApprovalGroup.OLDER_MAX) pending.keys.firstOrNull()?.let { pending.remove(it) }
        pending[review.member.id] = Pending(setting, value)
        if (!shared.add(review.member)) { pending.remove(review.member.id); return text("Too many changes are waiting. Decide them first.") }
        base.put("status", "review_required").put("destructive", setting.destructive)
        if (setting.toggle) base.put("value", raw)
        review.fields.forEach { (key, field) -> base.put(key, (field as JsonPrimitive).content) }
        return base
    }
}
