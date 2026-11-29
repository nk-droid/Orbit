package com.orbit.app
import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import org.json.JSONObject
import java.net.URLEncoder
import java.util.UUID

/** Settings and wording for device-targeted commands, from shared/config/device-tool.json (pure, so JVM tests can use it). */
object DeviceCommandModel {
    private val config by lazy { Json.parseToJsonElement(BuildConfig.DEVICE_TOOL).jsonObject }
    val name: String get() = config["name"]!!.jsonPrimitive.content
    val description: String get() = config["description"]!!.jsonPrimitive.content
    val instruction: String get() = config["instruction"]!!.jsonPrimitive.content
    val operations: List<String> get() = config["operations"]!!.jsonArray.map { it.jsonPrimitive.content }
    val actions: List<String> get() = config["actions"]!!.jsonObject.keys.toList()
    val terminal: Set<String> get() = config["terminalStatuses"]!!.jsonArray.map { it.jsonPrimitive.content }.toSet()
    private val poll get() = config["pollSeconds"]!!.jsonObject
    val foregroundPollMillis: Long get() = poll["foreground"]!!.jsonPrimitive.long * 1000
    val backgroundPollMillis: Long get() = poll["background"]!!.jsonPrimitive.long * 1000
    val waitMillis: Long get() = config["waitSeconds"]!!.jsonPrimitive.long * 1000
    private val ttlMinutes get() = config["ttlSeconds"]!!.jsonPrimitive.long / 60
    val messageLimit: Int get() = config["limits"]!!.jsonObject["message"]!!.jsonPrimitive.int
    val cardFields = listOf("kind", "title", "body", "items", "chart")
    val argFields = listOf("operation", "device", "action", "commandId", "url") + cardFields
    private fun text(obj: JsonObject?, key: String) = (obj?.get(key) as? JsonPrimitive)?.takeIf { it.isString }?.content
    /** What the assistant and the sender's note say about an outcome. Mirrors the web and macOS wording. */
    fun outcome(command: JsonObject): String {
        val target = command["target"] as? JsonObject
        val where = text(target, "displayName") ?: "the other device"
        val message = text(command, "message").orEmpty()
        val open = text(command, "action") == "open_url"
        return when (text(command, "status")) {
            "done" -> if (open) "Opened in Chrome on $where." else "Shown on $where."
            "needs_tap" -> "Waiting for you to tap Open on $where."
            "declined" -> "Dismissed on $where."
            "failed" -> "$where couldn’t do it" + if (message.isNotEmpty()) ": $message" else "."
            "expired" -> "$where didn’t pick this up in time. Nothing happened there."
            "delivered" -> "Delivered to $where. Waiting for it to finish."
            else -> if ((target?.get("online") as? JsonPrimitive)?.booleanOrNull == true) "Sent to $where. Waiting for it to pick this up." else "$where isn’t open right now. It will show this if Orbit opens there within $ttlMinutes minutes."
        }
    }
    /** The assistant's arguments: only known fields and operations (it has no approve or tap operation). */
    fun checkArgs(keys: Set<String>, operation: String?) {
        require(keys.all { it in argFields } && operation in operations) { "Unsupported device operation or field." }
    }
    /** The web address for an open_url command, checked by the shared URL rule; throws a plain message when it can't be opened. */
    fun checkedUrl(raw: String?): String = requireNotNull(UrlRules.safe(UrlRules.withHttps(raw))) { "Use a full web address starting with http:// or https://." }
    /** The card fields a remote show_card command may carry; the local present() validates them fully. */
    fun cardArgs(args: JsonObject): JsonObject = JsonObject(args.filterKeys { it in cardFields })
}

/** Sends actions to the user's other devices and runs the ones sent here. Polls while the process is alive; never opens anything without a tap. */
class DeviceCommandStore(private val tasks: TaskStore, private val cards: TaskCardStore) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var poller: Job? = null
    private var fast: Boolean? = null
    private var generation = 0
    /** Outcomes reached here; a redelivered command re-sends its outcome instead of running again. */
    private val handled = mutableMapOf<String, Pair<String, String>>()
    fun watch(visible: Boolean) {
        if (poller != null && fast == visible) return
        fast = visible; poller?.cancel()
        poller = scope.launch { while (isActive) { poll(); delay(if (visible) DeviceCommandModel.foregroundPollMillis else DeviceCommandModel.backgroundPollMillis) } }
    }
    fun close() { generation++; poller?.cancel(); poller = null; scope.cancel() }
    suspend fun poll() {
        if (tasks.revoked) return
        val stamp = generation
        val reply = runCatching { tasks.request("GET", "/device-commands/inbox") }.getOrNull() ?: return
        if (stamp != generation || reply.status != 200) return
        for (item in (reply.json["items"] as? JsonArray).orEmpty()) {
            if (stamp != generation) return
            val command = item.jsonObject
            val id = (command["id"] as? JsonPrimitive)?.content ?: continue
            val outcome = handled.getOrPut(id) { run(command) }
            report(id, outcome.first, outcome.second)
        }
    }
    private fun run(command: JsonObject): Pair<String, String> {
        val sender = ((command["sender"] as? JsonObject)?.get("displayName") as? JsonPrimitive)?.content ?: "another device"
        if ((command["action"] as? JsonPrimitive)?.content != "show_card") return "failed" to "This device can’t open pages. Only a Mac can."
        val shown = cards.present(JSONObject(DeviceCommandModel.cardArgs((command["args"] as? JsonObject) ?: JsonObject(emptyMap())).toString()))
        return if (shown.optString("status") == "displayed") "done" to "Shown from $sender" else "failed" to shown.optString("error", "The card could not be shown.")
    }
    private suspend fun report(id: String, status: String, message: String) {
        runCatching { tasks.request("POST", "/device-commands/${URLEncoder.encode(id, "UTF-8")}/result", buildJsonObject { put("status", status); put("message", TextRules.take(message, DeviceCommandModel.messageLimit)) }) }
    }
    private suspend fun get(id: String): JsonObject? {
        val reply = tasks.request("GET", "/device-commands/${URLEncoder.encode(id, "UTF-8")}")
        return if (reply.status == 200) reply.json["command"] as? JsonObject else null
    }
    private fun error(text: String) = JSONObject().put("status", "error").put("error", text)
    private fun detail(json: JsonObject) = json["detail"] as? JsonObject
    /** The use_device tool: list devices, send one action, or read an outcome. */
    suspend fun tool(args: JSONObject): JSONObject = try {
        DeviceCommandModel.checkArgs(args.keys().asSequence().toSet(), args.optString("operation"))
        when (args.getString("operation")) {
            "devices" -> {
                val reply = tasks.request("GET", "/device-commands/devices")
                if (reply.status != 200) error(((detail(reply.json)?.get("message")) as? JsonPrimitive)?.content ?: "Orbit could not list your devices.")
                else JSONObject().put("status", "ok").put("devices", org.json.JSONArray((reply.json["items"] as? JsonArray).toString()))
            }
            "status" -> {
                val command = args.optString("commandId").takeIf { it.isNotEmpty() }?.let { get(it) } ?: throw IllegalArgumentException("That device action was not found.")
                JSONObject().put("status", (command["status"] as JsonPrimitive).content).put("commandId", (command["id"] as JsonPrimitive).content).put("outcome", DeviceCommandModel.outcome(command))
            }
            else -> send(args)
        }
    } catch (failure: CancellationException) { throw failure } catch (failure: Exception) { error(Plain.of(failure, "The device action failed.")) }
    private suspend fun send(args: JSONObject): JSONObject {
        val action = args.optString("action")
        require(action in DeviceCommandModel.actions) { "Choose show_card or open_url." }
        val device = TextRules.trim(args.optString("device"))
        require(device.isNotEmpty()) { "Say which device, for example mac or phone." }
        val payload = if (action == "open_url") buildJsonObject { put("url", DeviceCommandModel.checkedUrl(args.optString("url"))) }
            else Json.parseToJsonElement(JSONObject().also { out -> DeviceCommandModel.cardFields.filter(args::has).forEach { out.put(it, args.get(it)) } }.toString()).jsonObject
        val reply = tasks.request("POST", "/device-commands", buildJsonObject { put("operationId", UUID.randomUUID().toString()); put("device", device); put("action", action); put("args", payload) })
        if (reply.status != 200) {
            val detail = detail(reply.json)
            val out = error((detail?.get("message") as? JsonPrimitive)?.content ?: "Orbit could not reach your other devices.").put("code", (detail?.get("code") as? JsonPrimitive)?.content ?: "unavailable")
            (detail?.get("devices") as? JsonArray)?.let { list -> out.put("devices", org.json.JSONArray(list.mapNotNull { ((it as? JsonObject)?.get("displayName") as? JsonPrimitive)?.content })) }
            return out
        }
        var command = reply.json["command"] as JsonObject
        val deadline = System.currentTimeMillis() + DeviceCommandModel.waitMillis
        fun status() = (command["status"] as JsonPrimitive).content
        while (status() !in DeviceCommandModel.terminal && status() != "needs_tap" && System.currentTimeMillis() < deadline) {
            delay(1000); command = get((command["id"] as JsonPrimitive).content) ?: command
        }
        val where = ((command["target"] as? JsonObject)?.get("displayName") as? JsonPrimitive)?.content ?: "device"
        cards.present(JSONObject().put("kind", "note").put("title", TextRules.take((if (action == "open_url") "Open on " else "Sent to ") + where, 120)).put("body", TextRules.take("${(command["label"] as? JsonPrimitive)?.content.orEmpty()}\n${DeviceCommandModel.outcome(command)}", 1200)))
        return JSONObject().put("status", status()).put("commandId", (command["id"] as JsonPrimitive).content).put("device", where).put("outcome", DeviceCommandModel.outcome(command))
    }
}
