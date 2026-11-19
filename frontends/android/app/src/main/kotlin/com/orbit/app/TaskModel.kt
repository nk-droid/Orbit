package com.orbit.app
import kotlinx.serialization.json.*
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
/** What a send attempt means for a queued command. */
enum class SendOutcome { SENT, RETRY, FINAL, REVOKED }
/** One command waiting to be sent. expectedRevision stays null until the command is at the front of its task's queue, then it is frozen so retries send identical bodies. */
data class TaskCommand(val commandId: String, val taskId: String, val type: String, val expectedRevision: Int?, val payload: JsonObject, val source: String, val errorCode: String? = null, val errorMessage: String? = null) {
    fun body(revision: Int): JsonObject = buildJsonObject { put("commandId", commandId); put("taskId", taskId); put("type", type); put("expectedRevision", revision); put("payload", payload); put("source", source) }
    fun json(): JsonObject = buildJsonObject {
        put("commandId", commandId); put("taskId", taskId); put("type", type); put("expectedRevision", expectedRevision?.let { JsonPrimitive(it) } ?: JsonNull)
        put("payload", payload); put("source", source); errorCode?.let { put("errorCode", it) }; errorMessage?.let { put("errorMessage", it) }
    }
    companion object {
        fun from(value: JsonObject) = TaskCommand(TaskModel.text(value, "commandId")!!, TaskModel.text(value, "taskId")!!, TaskModel.text(value, "type")!!, (value["expectedRevision"] as? JsonPrimitive)?.intOrNull,
            value["payload"] as? JsonObject ?: JsonObject(emptyMap()), TaskModel.text(value, "source") ?: "user", TaskModel.text(value, "errorCode"), TaskModel.text(value, "errorMessage"))
    }
}
/** The durable outbox rules, free of Android classes so JVM tests can drive them. Commands go out in order per task; tasks are independent. */
class TaskOutbox(initial: List<TaskCommand> = emptyList()) {
    var commands: List<TaskCommand> = initial; private set
    fun enqueue(command: TaskCommand) { commands = commands + command }
    fun pending(taskId: String) = commands.filter { it.taskId == taskId }
    fun hasError(taskId: String) = pending(taskId).any { it.errorCode != null }
    /** The next command to send for each task: the first one, unless it was rejected (then that task waits for the user to discard it). */
    fun heads(): List<TaskCommand> = commands.groupBy { it.taskId }.values.mapNotNull { queue -> queue.first().takeIf { it.errorCode == null } }
    fun bind(commandId: String, revision: Int) { commands = commands.map { if (it.commandId == commandId && it.expectedRevision == null) it.copy(expectedRevision = revision) else it } }
    fun acknowledge(commandId: String) { commands = commands.filter { it.commandId != commandId } }
    fun reject(commandId: String, code: String, message: String) { commands = commands.map { if (it.commandId == commandId) it.copy(errorCode = code, errorMessage = message) else it } }
    fun discard(taskId: String) { commands = commands.filter { it.taskId != taskId } }
    fun clear() { commands = emptyList() }
    /** True when an earlier command for the same task was rejected. */
    fun blocked(command: TaskCommand): Boolean { val queue = pending(command.taskId); return queue.takeWhile { it.commandId != command.commandId }.any { it.errorCode != null } }
}
/** Pure cross-device task rules shared by the store, the card and the JVM tests (spec: cross-device-task-continuation). */
object TaskModel {
    val settings: JsonObject = Json.parseToJsonElement(BuildConfig.TASK_TOOL).jsonObject
    val name: String = settings.getValue("name").jsonPrimitive.content
    val description: String = settings.getValue("description").jsonPrimitive.content
    val instruction: String = settings.getValue("instruction").jsonPrimitive.content
    val operations: List<String> = settings.getValue("operations").jsonArray.map { it.jsonPrimitive.content }
    val stepKinds: List<String> = settings.getValue("stepKinds").jsonArray.map { it.jsonPrimitive.content }
    val terminal: Set<String> = settings.getValue("terminalStatuses").jsonArray.map { it.jsonPrimitive.content }.toSet()
    val statusLabels: Map<String, String> = settings.getValue("statusLabels").jsonObject.mapValues { it.value.jsonPrimitive.content }
    private val errorCodes: JsonObject = settings.getValue("errorCodes").jsonObject
    private val limits: JsonObject = settings.getValue("limits").jsonObject
    val listMax: Int = limits.getValue("listMax").jsonPrimitive.int
    val foregroundPollMillis: Long = settings.getValue("pollSeconds").jsonObject.getValue("foreground").jsonPrimitive.long * 1000
    val backgroundPollMillis: Long = settings.getValue("pollSeconds").jsonObject.getValue("background").jsonPrimitive.long * 1000
    private val backoff = settings.getValue("backoffSeconds").jsonObject
    fun backoffMillis(attempt: Int): Long = minOf(backoff.getValue("max").jsonPrimitive.long, backoff.getValue("min").jsonPrimitive.long shl minOf(attempt, 10)) * 1000
    private val messages = mapOf(
        "revision_conflict" to "Changed on another device. Review the latest version.", "approval_stale" to "The plan changed on another device. Review the latest version, then approve again.",
        "invalid_transition" to "That is no longer possible for this task. Review the latest version.", "command_reused" to "This change was already used for something else.",
        "user_action_required" to "This needs you. Use the buttons on the task card.", "step_locked" to "A step that is already done or applied can’t be changed.", "not_found" to "This task is no longer available.")
    fun label(status: String?) = statusLabels[status] ?: (status ?: "")
    fun text(value: JsonObject?, key: String): String? = (value?.get(key) as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull
    fun message(code: String?, fallback: String?): String = messages[code] ?: fallback ?: "The change was rejected. Review the latest version."
    /** 200 is acknowledged; device_revoked ends task use; task_busy, 401, 429 and 5xx are retried; other 4xx are final (requirement 6.3). */
    fun classify(status: Int, code: String?): SendOutcome = when {
        status == 200 -> SendOutcome.SENT
        code == "device_revoked" -> SendOutcome.REVOKED
        status >= 500 || status == 429 || status == 401 || code == "task_busy" -> SendOutcome.RETRY
        status in listOf(400, 403, 404, 409, 422) -> SendOutcome.FINAL
        else -> SendOutcome.RETRY
    }
    fun isFinalCode(code: String): Boolean = (errorCodes[code] as? JsonObject)?.get("final")?.jsonPrimitive?.booleanOrNull ?: true
    fun revision(task: JsonObject?): Int = (task?.get("revision") as? JsonPrimitive)?.intOrNull ?: 0
    /** Keeps the checkpoint with the highest revision, so out-of-order responses can't move a task backwards. */
    fun merge(existing: Map<String, JsonObject>, incoming: JsonObject): Map<String, JsonObject> {
        val id = text(incoming, "id") ?: return existing
        return if (revision(existing[id]) > revision(incoming)) existing else existing + (id to incoming)
    }
    fun deviceLabel(ref: JsonObject): String = (text(ref, "displayName") ?: "Unknown device") + if ((ref["removed"] as? JsonPrimitive)?.booleanOrNull == true) " (removed)" else ""
    private fun flag(ref: JsonObject?, key: String) = (ref?.get(key) as? JsonPrimitive)?.booleanOrNull == true
    data class Indicators(val label: String, val origin: String, val focus: String?, val approval: String?)
    /** The indicator lines every client shows (design §8). shared/fixtures/task-contract.json records the expected text. */
    fun indicators(task: JsonObject): Indicators {
        val origin = task["originDevice"] as JsonObject; val focus = task["focusDevice"] as? JsonObject; val approval = task["approval"] as? JsonObject
        val decision = text(approval, "decision")
        return Indicators(label(text(task, "status")), "Started on " + deviceLabel(origin) + if (flag(origin, "current")) " (this device)" else "",
            focus?.let { "Continuing on " + deviceLabel(it) + if (flag(it, "online")) " · online" else "" },
            if (decision == "granted" || decision == "rejected") (if (decision == "granted") "Approved on " else "Rejected on ") + deviceLabel(approval!!["decidedByDevice"] as JsonObject) else null)
    }
    /** A reminder step's time in this device's zone, naming the stored zone when it differs. */
    fun stepTime(step: JsonObject, zone: String = ZoneId.systemDefault().id): String {
        val detail = step["detail"] as? JsonObject ?: return ""
        val text = DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withZone(ZoneId.of(zone)).format(Instant.parse(text(detail, "dueAt")!!))
        val stored = text(detail, "timezone")
        return "$text · $zone" + if (stored != null && stored != zone) " (set in $stored)" else ""
    }
    /** Resolves a model's steps with the device clock rules; due times are sent as UTC plus the device zone. */
    fun resolveSteps(steps: JsonArray, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): JsonArray = JsonArray(steps.map { raw ->
        val item = raw as? JsonObject ?: throw IllegalArgumentException("Each step must be an object.")
        require(item.keys.all { it in listOf("id", "kind", "title", "dueLocal", "delayMinutes", "utcOffset") }) { "Unsupported step field." }
        val kind = text(item, "kind"); require(kind in stepKinds) { "Use kind checklist or reminder.create." }
        buildJsonObject {
            put("kind", kind!!); put("title", text(item, "title") ?: ""); text(item, "id")?.let { put("id", it) }
            if (kind == "reminder.create") {
                val due = DeviceTime.schedule(text(item, "dueLocal"), (item["delayMinutes"] as? JsonPrimitive)?.doubleOrNull, text(item, "utcOffset"), now, zone) ?: throw IllegalArgumentException("A reminder step needs dueLocal or delayMinutes.")
                put("dueAt", DeviceTime.canonical(due)); put("timezone", zone.id)
            } else require(!item.containsKey("dueLocal") && !item.containsKey("delayMinutes")) { "A checklist step has no due time." }
        }
    })
    /** What the assistant is told about a task: never the approval digest, always marked as data. */
    fun modelView(task: JsonObject): JsonObject = buildJsonObject {
        put("taskId", text(task, "id") ?: ""); put("title", text(task, "title") ?: ""); put("summary", text(task, "summary") ?: ""); put("status", text(task, "status") ?: ""); put("statusLabel", label(text(task, "status"))); put("revision", revision(task))
        put("steps", JsonArray((task["steps"] as? JsonArray ?: JsonArray(emptyList())).map { s -> val step = s.jsonObject
            buildJsonObject { put("stepId", text(step, "id") ?: ""); put("kind", text(step, "kind") ?: ""); put("title", text(step, "title") ?: ""); put("status", text(step, "status") ?: "")
                if (step.containsKey("detail")) put("due", stepTime(step)); text(step["result"] as? JsonObject, "error")?.let { put("error", it) } } }))
        put("waitingForUser", text(task, "status") in listOf("awaiting_approval", "needs_attention"))
    }
    /** The assistant may only create, revise, submit, cancel, get and list. Approval, rejection, ticking and focus are card buttons. */
    fun checkToolArgs(args: JsonObject) {
        require(args.keys.all { it in listOf("operation", "taskId", "title", "summary", "steps") }) { "Unsupported task operation or field." }
        require(text(args, "operation") in operations) { "Unsupported task operation or field." }
    }
}
