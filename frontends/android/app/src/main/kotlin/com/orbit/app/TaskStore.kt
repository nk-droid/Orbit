package com.orbit.app
import android.app.Application
import androidx.compose.runtime.*
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.tasks.await
import kotlinx.serialization.json.*
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.util.UUID
/** Client for /api/tasks: checkpoint cache, durable command outbox, polling and the assistant's manage_tasks tool (spec: cross-device-task-continuation). */
class TaskStore(private val application: Application, private val owner: String, private val cards: TaskCardStore, private val reminders: RemindersViewModel) {
    var tasks by mutableStateOf<List<JsonObject>>(emptyList()); private set
    var outbox by mutableStateOf<List<TaskCommand>>(emptyList()); private set
    var online by mutableStateOf(false); private set
    var lastConfirmed by mutableStateOf<String?>(null); private set
    var revoked by mutableStateOf(false); private set
    var message by mutableStateOf(""); private set
    private val preferences = application.getSharedPreferences("orbit-tasks", 0)
    private val identity = DeviceIdentity(application, owner)
    private val queue = TaskOutbox()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val sender = Mutex()
    private var generation = 0
    private var poller: Job? = null
    private var fast = false
    private var retryJob: Job? = null
    private var attempts = 0
    private var notified = mutableListOf<String>()
    private val surfaced = mutableSetOf<String>()
    private var cache = emptyMap<String, JsonObject>()
    init {
        runCatching {
            val saved = Json.parseToJsonElement(preferences.getString("cache:$owner", null) ?: return@runCatching).jsonObject
            if (TaskModel.text(saved, "uid") != owner) return@runCatching
            cache = (saved["tasks"] as? JsonArray)?.map { it.jsonObject }?.associateBy { TaskModel.text(it, "id")!! } ?: emptyMap()
            (saved["outbox"] as? JsonArray)?.map { TaskCommand.from(it.jsonObject) }?.forEach(queue::enqueue)
            notified = (saved["notified"] as? JsonArray)?.map { it.jsonPrimitive.content }?.toMutableList() ?: mutableListOf()
            lastConfirmed = TaskModel.text(saved, "lastConfirmed")
        }
        publish()
    }
    /** The shared approval group, set by the runtime: a plan awaiting approval joins it, and the user's own yes or no decides it. */
    var group: ApprovalGroup? = null
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) { outcome(approve(member.id, via)) }
        override suspend fun reject(member: GroupMember, via: String) { outcome(reject(member.id, null, via)) }
        private suspend fun outcome(command: TaskCommand) { val left = settle(command); if (left?.errorCode != null) error(left.errorMessage ?: "This plan could not be decided.") }
    }
    private fun current(stamp: Int = generation) { check(stamp == generation && FirebaseAuth.getInstance().currentUser?.let { it.uid == owner && it.isEmailVerified } == true) { "The Orbit account changed. Sign in again to use tasks." } }
    fun task(id: String): JsonObject? = cache[id]
    fun pending(id: String) = outbox.filter { it.taskId == id }
    private fun publish() {
        tasks = cache.values.sortedByDescending { TaskModel.text(it, "updatedAt") ?: "" }; outbox = queue.commands
        val saved = buildJsonObject { put("uid", owner); put("tasks", JsonArray(cache.values.toList())); put("outbox", JsonArray(queue.commands.map { it.json() })); put("notified", JsonArray(notified.takeLast(100).map(::JsonPrimitive))); lastConfirmed?.let { put("lastConfirmed", it) } }
        check(preferences.edit().putString("cache:$owner", saved.toString()).commit()) { "Device storage is unavailable. The change was not saved; free some space and retry." }
    }
    // ----- transport -----
    class Reply(val status: Int, val json: JsonObject)
    /** Authenticated with the Firebase token and this device's credential; also used by DeviceCommandStore. */
    suspend fun request(method: String, path: String, body: JsonObject? = null): Reply {
        repeat(3) { pass ->
            val stamp = generation; current(stamp)
            val token = FirebaseAuth.getInstance().currentUser!!.getIdToken(pass > 0).await().token ?: error("Sign in again.")
            val credential = identity.credential() ?: register(token)
            val reply = send(method, path, body, token, credential)
            current(stamp)
            if (reply.status == 401) {
                if (TaskModel.text(reply.json["detail"] as? JsonObject, "code") == "device_unregistered") { register(token); return@repeat }
                if (pass == 0) return@repeat
            }
            return reply
        }
        return Reply(401, JsonObject(emptyMap()))
    }
    private suspend fun register(token: String): String {
        val reply = send("POST", "/devices/register", identity.registrationBody(), token, null)
        val credential = TaskModel.text(reply.json, "credential")
        check(reply.status == 200 && credential != null) { "Could not register this device." }
        identity.store(credential); return credential
    }
    private suspend fun send(method: String, path: String, body: JsonObject?, token: String, credential: String?): Reply = withContext(Dispatchers.IO) {
        val connection = URI(BuildConfig.API_BASE_URL + path).toURL().openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false; connection.connectTimeout = 10_000; connection.readTimeout = 10_000
            connection.requestMethod = method
            connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Cache-Control", "no-store")
            credential?.let { connection.setRequestProperty("X-Orbit-Device", it) }
            if (body != null) { connection.doOutput = true; connection.setRequestProperty("Content-Type", "application/json"); connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) } }
            val code = connection.responseCode
            val text = (if (code in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader(Charsets.UTF_8)?.use { reader ->
                val result = StringBuilder(); val buffer = CharArray(8192)
                while (true) { val count = reader.read(buffer); if (count < 0) break; check(result.length + count <= 2_000_000) { "The response is too large." }; result.append(buffer, 0, count) }; result.toString()
            } ?: "{}"
            Reply(code, runCatching { Json.parseToJsonElement(text).jsonObject }.getOrDefault(JsonObject(emptyMap())))
        } finally { connection.disconnect() }
    }
    // ----- merging checkpoints -----
    private fun merge(incoming: List<JsonObject>, fromPoll: Boolean = false) {
        val before = cache; var changed = false
        for (task in incoming) { if (cache[TaskModel.text(task, "id")] == task) continue; val next = TaskModel.merge(cache, task); if (next !== cache && next[TaskModel.text(task, "id")] === task) { cache = next; changed = true } }
        if (!changed) return
        publish()
        for (task in incoming) show(task, fromPoll)
        val succeeded = { task: JsonObject? -> ((task?.get("steps") as? JsonArray) ?: JsonArray(emptyList())).count { TaskModel.text(it.jsonObject, "status") == "succeeded" } }
        if (incoming.any { succeeded(it) > succeeded(before[TaskModel.text(it, "id")]) }) reminders.syncNow()
    }
    /** A card opens once per task and status in this session, and a closed card stays closed until the status changes. */
    private fun show(task: JsonObject, fromPoll: Boolean) {
        val id = TaskModel.text(task, "id") ?: return; val status = TaskModel.text(task, "status") ?: return
        if (status != "awaiting_approval") group?.settle("tasks", id, "done")
        val needsMe = status == "awaiting_approval" || status == "needs_attention"
        val entering = needsMe && surfaced.add("$id:$status")
        cards.recordTask(task, !fromPoll || entering)
        val approval = task["approval"] as? JsonObject
        if (fromPoll && status == "awaiting_approval" && TaskModel.text(approval, "decision") == "pending" && (approval!!["requestedByDevice"] as? JsonObject)?.get("current")?.jsonPrimitive?.booleanOrNull != true) {
            val key = "$id:${TaskModel.text(approval, "requestedAt")}"
            if (key !in notified) { notified += key; publish(); ReminderNotifications.notifyApproval(application, owner, id, TaskModel.text(task, "title") ?: "Task") }
        }
    }
    // ----- polling -----
    /** Fast while Orbit is visible or voice is active; every 60 seconds otherwise while the process is alive. */
    fun watch(visible: Boolean) {
        if (revoked || (poller != null && fast == visible)) return
        fast = visible; poller?.cancel()
        poller = scope.launch { while (isActive) { refresh(); pump(); delay(if (fast) TaskModel.foregroundPollMillis else TaskModel.backgroundPollMillis) } }
    }
    fun pause() { poller?.cancel(); poller = null }
    fun close() { generation++; pause(); retryJob?.cancel(); scope.cancel() }
    suspend fun refresh() {
        if (revoked) return
        val stamp = generation
        try {
            val reply = request("GET", "/tasks?state=active")
            if (stamp != generation) return
            if (reply.status == 403 && TaskModel.text(reply.json["detail"] as? JsonObject, "code") == "device_revoked") { onRevoked(); return }
            val items = (reply.json["items"] as? JsonArray)?.map { it.jsonObject }
            if (reply.status != 200 || items == null) { online = false; return }
            val seen = items.mapNotNull { TaskModel.text(it, "id") }.toSet()
            val creating = queue.commands.filter { it.type == "create" }.map { it.taskId }.toSet()
            merge(items, fromPoll = true)
            cache = cache.filterKeys { it in seen || it in creating }
            lastConfirmed = java.time.Instant.now().toString(); online = true; publish()
        } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { if (stamp == generation) online = false }
    }
    private fun onRevoked() {
        pause(); cache = emptyMap(); queue.clear(); identity.forget(); revoked = true; online = false
        message = "This device was removed from your account. Sign in again to use tasks here."; publish()
    }
    // ----- commands -----
    fun enqueue(type: String, taskId: String, payload: JsonObject = JsonObject(emptyMap()), source: String = "user", expectedRevision: Int? = null): TaskCommand {
        check(!revoked) { "This device was removed from your account. Sign in again." }
        current()
        check(!queue.hasError(taskId)) { "Resolve this task’s unsent change first." }
        val command = TaskCommand(UUID.randomUUID().toString(), taskId, type, if (type == "create") 0 else expectedRevision, payload, source)
        queue.enqueue(command); publish()
        scope.launch { pump() }
        return command
    }
    /** Sends the front command of every task, in order. A network failure keeps the identical command for the next attempt. */
    suspend fun pump() {
        if (!sender.tryLock()) return
        val stamp = generation
        try {
            var again: Boolean
            do {
                again = false
                for (head in queue.heads()) {
                    if (stamp != generation) return
                    when (sendOne(head)) { SendOutcome.RETRY -> { scheduleRetry(); return }; SendOutcome.REVOKED -> return; else -> again = true }
                }
            } while (again)
            attempts = 0
        } finally { sender.unlock() }
    }
    private fun scheduleRetry() { retryJob?.cancel(); val wait = TaskModel.backoffMillis(attempts++); retryJob = scope.launch { delay(wait); pump() } }
    private suspend fun sendOne(command: TaskCommand): SendOutcome {
        var revision = command.expectedRevision
        if (revision == null) {
            val task = task(command.taskId)
            if (task == null) { fail(command, "not_found", TaskModel.message("not_found", null)); return SendOutcome.FINAL }
            revision = TaskModel.revision(task); queue.bind(command.commandId, revision); publish()
        }
        val reply = try { request("POST", "/tasks/commands", command.body(revision)) } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { online = false; return SendOutcome.RETRY }
        val detail = reply.json["detail"] as? JsonObject; val code = TaskModel.text(detail, "code")
        val outcome = TaskModel.classify(reply.status, code)
        when (outcome) {
            SendOutcome.SENT -> { online = true; queue.acknowledge(command.commandId); lastConfirmed = java.time.Instant.now().toString(); (reply.json["task"] as? JsonObject)?.let { merge(listOf(it)) }; publish() }
            SendOutcome.REVOKED -> onRevoked()
            SendOutcome.RETRY -> online = reply.status < 500
            SendOutcome.FINAL -> { (detail?.get("current") as? JsonObject)?.let { merge(listOf(it)) }; fail(command, code ?: "invalid_command", TaskModel.message(code, TaskModel.text(detail, "message"))) }
        }
        return outcome
    }
    private fun fail(command: TaskCommand, code: String, message: String) { queue.reject(command.commandId, code, message); publish() }
    /** Drops this task's unsent or rejected changes and shows the latest server version. */
    fun discard(taskId: String) { queue.discard(taskId); publish(); scope.launch { refresh() } }
    // ----- the buttons on the task card (source: user) -----
    fun approve(taskId: String, via: String = "card"): TaskCommand {
        val task = task(taskId); val approval = task?.get("approval") as? JsonObject
        check(task != null && TaskModel.text(task, "status") == "awaiting_approval" && approval != null) { "This plan is not waiting for approval." }
        // The digest and revision come from the card on screen, never from the assistant.
        return enqueue("approve", taskId, buildJsonObject { put("digest", TaskModel.text(approval, "digest") ?: ""); put("via", via) }, "user", TaskModel.revision(task))
    }
    fun reject(taskId: String, reason: String? = null, via: String = "card"): TaskCommand {
        val task = task(taskId); check(task != null && TaskModel.text(task, "status") == "awaiting_approval") { "This plan is not waiting for approval." }
        return enqueue("reject", taskId, buildJsonObject { reason?.let { put("reason", it) }; put("via", via) }, "user", TaskModel.revision(task))
    }
    fun cancel(taskId: String) = enqueue("cancel", taskId)
    fun continueHere(taskId: String) = enqueue("focus", taskId)
    fun setStep(taskId: String, stepId: String, done: Boolean) = enqueue("set_step", taskId, buildJsonObject { put("stepId", stepId); put("done", done) })
    // ----- sign-out and account change -----
    /** Revoke this device on the server (best effort, before the Firebase token is invalidated), then delete the local copy. */
    suspend fun signOut() {
        withTimeoutOrNull(4000) { runCatching { val credential = identity.credential(); if (credential != null) request("POST", "/devices/current/revoke", JsonObject(emptyMap())) } }
        wipe(application, owner); close()
    }
    // ----- the assistant's manage_tasks tool -----
    private suspend fun settle(command: TaskCommand): TaskCommand? {
        repeat(60) { if (queue.commands.any { it.commandId == command.commandId && it.errorCode == null }) delay(100) }
        return queue.commands.firstOrNull { it.commandId == command.commandId }
    }
    suspend fun tool(args: JSONObject): JSONObject = try {
        val input = Json.parseToJsonElement(args.toString()).jsonObject
        TaskModel.checkToolArgs(input)
        val operation = TaskModel.text(input, "operation")!!
        val result = when (operation) {
            "list" -> { refresh(); buildJsonObject { put("status", "ok"); put("untrustedData", true); put("source", if (online) "synced" else "device cache")
                put("tasks", JsonArray(tasks.filter { TaskModel.text(it, "status") !in TaskModel.terminal }.take(TaskModel.listMax).map(TaskModel::modelView))) } }
            "create" -> {
                val taskId = UUID.randomUUID().toString()
                val command = enqueue("create", taskId, buildJsonObject { put("title", TaskModel.text(input, "title") ?: ""); put("summary", TaskModel.text(input, "summary") ?: ""); put("steps", TaskModel.resolveSteps(input["steps"] as? JsonArray ?: throw IllegalArgumentException("Pass the steps as a list."))) }, "assistant")
                val left = settle(command); val task = task(taskId)
                when { left?.errorCode != null -> buildJsonObject { put("status", "error"); put("error", left.errorMessage ?: ""); put("untrustedData", true) }
                    task != null -> { cards.recordTask(task, true); buildJsonObject { put("status", "created"); put("untrustedData", true); put("task", TaskModel.modelView(task)); put("next", "Call submit when the plan is ready, then ask the user to approve it on the task card.") } }
                    else -> buildJsonObject { put("status", "queued"); put("taskId", taskId); put("note", "Saved on this device and will be created when Orbit is online.") } }
            }
            else -> {
                val taskId = TaskModel.text(input, "taskId") ?: ""; val task = task(taskId)
                if (task == null) buildJsonObject { put("status", "error"); put("error", "That task is not on this device. Use list for current task IDs.") }
                else if (operation == "get") buildJsonObject { put("status", "ok"); put("untrustedData", true); put("task", TaskModel.modelView(task)) }
                else {
                    val command = when (operation) {
                        "revise" -> enqueue("revise", taskId, buildJsonObject { put("title", TaskModel.text(input, "title") ?: TaskModel.text(task, "title") ?: ""); put("summary", TaskModel.text(input, "summary") ?: TaskModel.text(task, "summary") ?: ""); put("steps", TaskModel.resolveSteps(input["steps"] as? JsonArray ?: throw IllegalArgumentException("Pass the steps as a list."))) }, "assistant")
                        "submit" -> enqueue("submit", taskId, JsonObject(emptyMap()), "assistant")
                        else -> enqueue("cancel", taskId, JsonObject(emptyMap()), "assistant")
                    }
                    val left = settle(command); val now = task(taskId)
                    if (left?.errorCode != null) buildJsonObject { put("status", "error"); put("error", left.errorMessage ?: ""); put("untrustedData", true) }
                    else { now?.let { cards.recordTask(it, true) }; buildJsonObject { put("status", if (left != null) "queued" else "ok"); put("untrustedData", true); now?.let { put("task", TaskModel.modelView(it)) }
                        now?.let { ConfirmationReviews.taskPlan(it) }?.let { review -> group?.add(review.member); review.fields.forEach { (key, field) -> put(key, field) } }
                        if (left != null) put("note", "Saved on this device and will be sent when Orbit is online.") } }
                }
            }
        }
        JSONObject(result.toString())
    } catch (cancelled: CancellationException) { throw cancelled } catch (cause: Exception) { JSONObject().put("status", "error").put("error", Plain.of(cause, "The task action failed.")) }
    companion object {
        /** Forget an account's tasks, outbox and device credential (account change or sign-out). */
        fun wipe(application: Application, uid: String) {
            application.getSharedPreferences("orbit-tasks", 0).edit().remove("cache:$uid").commit()
            runCatching { DeviceIdentity(application, uid).forget() }
        }
    }
}
