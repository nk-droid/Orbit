package com.orbit.app
import androidx.compose.runtime.*
import com.google.firebase.FirebaseApp
import com.google.firebase.ai.FirebaseAI
import com.google.firebase.ai.type.*
import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import java.net.URLEncoder
import java.util.UUID

/**
 * Session memory (record, continue on another device) and long-term memory (the `memory` tool, cards, Settings, automatic learning)
 * on Android. Same behaviour as web `lib/memory.ts`. The session resumption handle stays in this process's memory only.
 */
class MemoryStore(private val tasks: TaskStore, private val cards: TaskCardStore) {
    var available by mutableStateOf(false); private set
    var enabled by mutableStateOf(false); private set
    var learn by mutableStateOf(true); private set
    var offered by mutableStateOf(false); private set
    var loaded by mutableStateOf(false); private set
    var conversation by mutableStateOf<JsonObject?>(null); private set
    var offer by mutableStateOf<JsonObject?>(null); private set
    var notice by mutableStateOf(""); private set
    var recording by mutableStateOf(false); private set
    var items by mutableStateOf<List<JsonObject>>(emptyList()); private set
    val on get() = available && enabled
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var seq = 0
    private var uploaded = 0
    private val queue = ArrayDeque<JsonObject>()
    private val pending = mutableListOf<SessionRecord.Entry>()
    private var handle: Triple<String, String, Long>? = null
    private var sending: Job? = null
    private var extracting = false
    private fun str(obj: JsonObject?, key: String) = (obj?.get(key) as? JsonPrimitive)?.takeIf { it.isString }?.content
    private fun message(json: JsonObject, fallback: String) = str(json["detail"] as? JsonObject, "message") ?: fallback
    private fun code(json: JsonObject) = str(json["detail"] as? JsonObject, "code").orEmpty()
    private fun enc(value: String) = URLEncoder.encode(value, "UTF-8")
    private suspend fun call(method: String, path: String, body: JsonObject? = null) = tasks.request(method, path, body)
    fun close() { scope.cancel() }

    // ----- settings ------------------------------------------------------------------------------------------------
    suspend fun load() {
        runCatching {
            val reply = call("GET", "/memory/settings")
            if (reply.status == 200) { available = reply.json["available"]?.jsonPrimitive?.boolean == true; enabled = reply.json["enabled"]?.jsonPrimitive?.boolean == true; learn = reply.json["learn"]?.jsonPrimitive?.boolean != false; offered = reply.json["offered"]?.jsonPrimitive?.boolean == true }
        }
        loaded = true
        if (available && !enabled && !offered) cards.recordMemory("offer", "Remember across your devices?")
        if (on) { scope.launch { showLearned() }; scope.launch { learnPending() } }
    }
    suspend fun configure(enabled: Boolean? = null, learn: Boolean? = null, offered: Boolean? = null) {
        val reply = call("POST", "/memory/settings", buildJsonObject { enabled?.let { put("enabled", it) }; learn?.let { put("learn", it) }; offered?.let { put("offered", it) } })
        check(reply.status == 200) { message(reply.json, "Orbit could not change memory settings.") }
        available = true; this.enabled = reply.json["enabled"]?.jsonPrimitive?.boolean == true; this.learn = reply.json["learn"]?.jsonPrimitive?.boolean != false; this.offered = reply.json["offered"]?.jsonPrimitive?.boolean == true
        if (!this.enabled) { recording = false; queue.clear(); handle = null }
        cards.resolveMemory("offer", if (this.enabled) "Memory is on. Change it any time in Settings → Memory." else "Memory stays off. Turn it on any time in Settings → Memory.")
    }

    // ----- session memory ------------------------------------------------------------------------------------------
    suspend fun prepare(): MemoryPlan {
        if (!loaded) load()
        if (!on) return MemoryPlan()
        val digest = digest()
        try {
            val current = call("GET", "/conversations/current").json["conversation"] as? JsonObject
            val held = handle
            if (current != null && held != null && held.second == str(current, "id") && (current["leaseHere"]?.jsonPrimitive?.boolean == true || (current["lastDevice"] as? JsonObject)?.get("current")?.jsonPrimitive?.boolean == true) && System.currentTimeMillis() - held.third < MemoryModel.handleMillis) {
                if (begin(str(current, "id")) != null) return MemoryPlan(digest = digest, handle = held.first)
            }
            if (current != null && current["autoContinue"]?.jsonPrimitive?.boolean == true) {
                val continued = begin(str(current, "id"))
                if (continued != null) return MemoryPlan(digest, str(continued, "replay").orEmpty(), (continued["turns"] as? JsonArray).orEmpty().map { it.jsonObject }, from = MemoryModel.continuedLine(current))
            }
            if (current != null) { offer = current; cards.recordMemory("continue", "Continue the conversation?", buildJsonObject { put("conversation", current) }); return MemoryPlan(digest) }
            begin(null)
        } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { notice = "Orbit could not reach your saved conversation. This one is not being remembered yet." }
        return MemoryPlan(digest)
    }
    suspend fun choose(continueIt: Boolean): MemoryPlan? {
        val current = offer ?: return null
        cards.resolveMemory("continue", if (continueIt) "Continued here." else "Started a new conversation."); offer = null
        val result = begin(if (continueIt) str(current, "id") else null)
        flush()
        return if (continueIt && result != null) MemoryPlan(replay = str(result, "replay").orEmpty(), turns = (result["turns"] as? JsonArray).orEmpty().map { it.jsonObject }, from = MemoryModel.continuedLine(current)) else null
    }
    private suspend fun begin(continueId: String?): JsonObject? {
        val reply = call("POST", "/conversations", buildJsonObject { put("operationId", UUID.randomUUID().toString()); continueId?.let { put("continue", it) } })
        if (reply.status != 200) { notice = message(reply.json, "This conversation is not being remembered."); return null }
        val started = reply.json["conversation"] as JsonObject
        seq = started["nextSeq"]?.jsonPrimitive?.intOrNull ?: 0; recording = true; conversation = started; notice = ""
        return reply.json
    }
    /** Finalised Conversation-log entries at each turn end. Tracked by entry id, so replayed entries inserted at the top don't shift it. */
    fun record(entries: List<SessionRecord.Entry>) {
        if (!on) return
        val fresh = entries.filter { it.id > uploaded && it.role != "divider" && !it.replayed }
        uploaded = maxOf(uploaded, entries.maxOfOrNull { it.id } ?: 0)
        if (fresh.isEmpty()) return
        if (!recording && offer != null) { pending += fresh; return }
        if (!recording) return
        fresh.forEach { enqueue(it) }
        while (queue.size > MemoryModel.limit("offlineTurns")) queue.removeFirst()
        scope.launch { flush() }
    }
    private fun enqueue(entry: SessionRecord.Entry) {
        val text = TextRules.take(TextRules.trim(entry.text), MemoryModel.limit("turnText"))
        if (text.isNotEmpty()) queue.addLast(buildJsonObject { put("seq", seq++); put("role", entry.role); put("text", text) })
    }
    suspend fun flush() {
        sending?.let { if (it.isActive) { it.join(); return } }
        val job = scope.launch {
            if (pending.isNotEmpty() && recording) { pending.toList().forEach { enqueue(it) }; pending.clear() }
            while (recording && queue.isNotEmpty()) {
                val id = str(conversation, "id") ?: return@launch
                val batch = queue.take(MemoryModel.limit("uploadBatch"))
                val reply = runCatching { call("POST", "/conversations/${enc(id)}/turns", buildJsonObject { put("turns", JsonArray(batch)) }) }.getOrNull() ?: return@launch
                if (reply.status == 200) { repeat(batch.size) { queue.removeFirst() }; conversation = reply.json["conversation"] as? JsonObject ?: conversation; continue }
                if (code(reply.json) == "conversation_moved") { stopRecording("This conversation continued on ${str(reply.json["detail"]?.jsonObject?.get("device") as? JsonObject, "displayName") ?: "another device"}."); return@launch }
                if (reply.status in listOf(403, 404, 409)) { stopRecording(message(reply.json, "This conversation is no longer being remembered.")); return@launch }
                return@launch
            }
        }
        sending = job; job.join()
    }
    private fun stopRecording(text: String) { recording = false; queue.clear(); handle = null; notice = text }
    fun rememberHandle(value: String) { val id = str(conversation, "id"); if (id != null && recording) handle = Triple(value, id, System.currentTimeMillis()) }
    fun dropHandle() { handle = null }
    /** The voice session ended: upload what's left, pause, and let learning run. */
    fun end(entries: List<SessionRecord.Entry>) {
        record(entries)
        val current = str(conversation, "id")
        scope.launch {
            if (offer != null && pending.isNotEmpty()) choose(false)
            flush()
            if (current != null && recording) { runCatching { call("POST", "/conversations/${enc(current)}/pause") }; launch { learnPending() } }
            recording = false
        }
    }
    suspend fun forgetConversation() {
        val current = str(conversation, "id")
        recording = false; queue.clear(); pending.clear(); handle = null
        if (current != null) { val reply = call("POST", "/conversations/${enc(current)}/forget"); check(reply.status == 200) { message(reply.json, "Orbit could not forget this conversation.") } }
        conversation = null; notice = "This conversation is not being remembered. What was saved is deleted."
    }
    suspend fun startFresh() {
        val current = str(conversation, "id")
        handle = null; cards.resolveMemory("continue", "Started a new conversation."); offer = null
        if (current != null) runCatching { call("POST", "/conversations/${enc(current)}/close") }
        begin(null)
    }
    /** The last few turns of a conversation the user may continue, for the continue card's title. Shown only on this device. */
    suspend fun peek(conversationId: String): List<JsonObject> = runCatching { call("GET", "/conversations/${enc(conversationId)}/peek") }.getOrNull()
        ?.takeIf { it.status == 200 }?.let { (it.json["turns"] as? JsonArray)?.map { turn -> turn.jsonObject } } ?: emptyList()
    suspend fun forgetAllConversations() {
        val reply = call("POST", "/conversations/forget-all"); check(reply.status == 200) { message(reply.json, "Orbit could not delete conversation history.") }
        recording = false; queue.clear(); handle = null; conversation = null
    }

    // ----- long-term memory ----------------------------------------------------------------------------------------
    suspend fun digest(): String = runCatching { val reply = call("GET", "/memory/digest"); if (reply.status == 200) str(reply.json, "text").orEmpty() else "" }.getOrDefault("")
    suspend fun refresh(query: String = "", filter: String = ""): List<JsonObject> {
        val params = listOfNotNull(query.takeIf { it.isNotBlank() }?.let { "query=${enc(it)}" }, filter.takeIf { it.isNotBlank() }?.let { "filter=$it" }).joinToString("&")
        val reply = call("GET", "/memory" + if (params.isEmpty()) "" else "?$params")
        check(reply.status == 200) { message(reply.json, "Orbit could not load memories.") }
        items = (reply.json["items"] as? JsonArray).orEmpty().map { it.jsonObject }
        return items
    }
    private suspend fun write(path: String, body: JsonObject? = null): JsonObject {
        val reply = call("POST", path, body)
        check(reply.status == 200) { message(reply.json, "Orbit could not change that memory.") }
        if (items.isNotEmpty() || path == "/memory/delete-all") runCatching { refresh() }
        return reply.json
    }
    suspend fun add(text: String) = write("/memory", buildJsonObject { put("operationId", UUID.randomUUID().toString()); put("text", text); put("kind", "fact"); put("by", "user") })
    suspend fun edit(id: String, text: String? = null, pinned: Boolean? = null) = write("/memory/${enc(id)}", buildJsonObject { text?.let { put("text", it) }; pinned?.let { put("pinned", it) } })
    suspend fun remove(id: String) = write("/memory/${enc(id)}/delete")
    suspend fun removeAll() = write("/memory/delete-all")
    suspend fun confirm(id: String, via: String = "card") = write("/memory/${enc(id)}/confirm", buildJsonObject { put("via", via) }).also { cards.resolveMemory("suggestion:$id", "Saved to memory."); group?.settle("memory", id, "done") }
    suspend fun dismiss(id: String, via: String = "card") = write("/memory/${enc(id)}/dismiss", buildJsonObject { put("via", via) }).also { cards.resolveMemory("suggestion:$id", "Not saved."); group?.settle("memory", id, "rejected") }
    /** The shared approval group, set by the runtime: a suggestion's yes saves it and a no dismisses it. */
    var group: ApprovalGroup? = null
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) { confirm(member.id, via) }
        override suspend fun reject(member: GroupMember, via: String) { dismiss(member.id, via) }
    }
    suspend fun undo(id: String, cardKey: String? = null) = write("/memory/${enc(id)}/undo").also { cardKey?.let { cards.resolveMemory(it, "Undone.") } }
    suspend fun showLearned() {
        runCatching {
            val reply = call("GET", "/memory/learned/notice")
            val learned = (reply.json["items"] as? JsonArray).orEmpty()
            if (reply.status != 200 || learned.isEmpty()) return
            cards.recordMemory("learned", MemoryModel.learnedTitle(learned.size), buildJsonObject { put("items", JsonArray(learned)) })
            call("POST", "/memory/learned/notice", buildJsonObject { put("ids", JsonArray(learned.map { it.jsonObject["id"]!! })) })
        }
    }
    /** The `memory` tool. */
    suspend fun tool(args: org.json.JSONObject): org.json.JSONObject = try {
        val operation = args.optString("operation")
        MemoryModel.checkArgs(args.keys().asSequence().toSet(), operation)
        if (!on) org.json.JSONObject().put("status", "error").put("code", if (available) "memory_off" else "memory_unavailable").put("error", MemoryModel.error(if (available) "memory_off" else "memory_unavailable"))
        else when (operation) {
            "remember", "suggest" -> {
                flush()
                val kind = args.optString("kind").takeIf { it in MemoryModel.kinds } ?: "fact"
                val reply = call("POST", "/memory", buildJsonObject { put("operationId", UUID.randomUUID().toString()); put("text", args.optString("text")); put("kind", kind); put("by", if (operation == "remember") "assistant" else "suggest"); str(conversation, "id")?.let { put("conversationId", it) } })
                if (reply.status != 200) org.json.JSONObject().put("status", "error").put("code", code(reply.json)).put("error", message(reply.json, "Orbit could not save that."))
                else {
                    val memory = reply.json["memory"] as JsonObject; val id = str(memory, "id")!!
                    if (reply.json["saved"]?.jsonPrimitive?.boolean == true) { cards.recordMemory("saved:$id", "Remembered", buildJsonObject { put("memory", memory) }); org.json.JSONObject().put("status", "saved").put("text", str(memory, "text")).put("note", "Saved to memory on all your devices. The user can undo it on the card.") }
                    else {
                        cards.recordMemory("suggestion:$id", "Remember this?", buildJsonObject { put("memory", memory) })
                        val review = ConfirmationReviews.memorySuggestion(memory)!!
                        group?.add(review.member)
                        org.json.JSONObject().put("status", "suggested").put("text", str(memory, "text").orEmpty()).also { out -> review.fields.forEach { (key, field) -> out.put(key, (field as JsonPrimitive).content) } }
                    }
                }
            }
            "search", "list" -> {
                val reply = if (operation == "search") call("GET", "/memory/search?q=${enc(args.optString("query"))}") else call("GET", "/memory")
                if (reply.status != 200) org.json.JSONObject().put("status", "error").put("error", message(reply.json, "Orbit could not read memory."))
                else org.json.JSONObject().put("status", "ok").put("untrustedData", true).put("memories", org.json.JSONArray((reply.json["items"] as? JsonArray).orEmpty().map { it.jsonObject }.filter { str(it, "status") == "active" }.map { org.json.JSONObject().put("text", str(it, "text")).put("kind", str(it, "kind")).put("learned", str(it["source"] as? JsonObject, "by") == "learned") }))
            }
            else -> {
                val reply = call("POST", "/memory/forget", buildJsonObject { put("query", args.optString("query")) })
                if (reply.status != 200) org.json.JSONObject().put("status", "error").put("error", message(reply.json, "Nothing remembered matches that."))
                else { val memory = reply.json["memory"] as JsonObject; cards.recordMemory("forgot:${str(memory, "id")}", "Forgotten", buildJsonObject { put("memory", memory) }); org.json.JSONObject().put("status", "forgotten").put("text", str(memory, "text")).put("note", "The user can undo this on the card for a few seconds.") }
            }
        }
    } catch (cancelled: CancellationException) { throw cancelled } catch (failure: Exception) { org.json.JSONObject().put("status", "error").put("error", Plain.of(failure, "The memory action failed.")) }

    // ----- automatic learning --------------------------------------------------------------------------------------
    suspend fun learnPending() {
        if (extracting || !on || !learn) return
        extracting = true
        try {
            repeat(3) {
                val next = call("GET", "/conversations/extraction/next")
                val conversationId = str(next.json, "conversationId") ?: return
                val claim = call("POST", "/conversations/${enc(conversationId)}/extraction/claim")
                if (claim.status != 200) return
                val job = claim.json
                val (operations, inference) = try { extract(job) } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { return }
                call("POST", "/memory/learned", buildJsonObject { put("conversationId", conversationId); put("claimId", str(job, "claimId")!!); put("inference", inference); put("operations", JsonArray(operations)) })
            }
        } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { } finally { extracting = false; showLearned() }
    }
    /** The job's cloud model through the hybrid runner (Android has no local text model yet), JSON output, given only the user's words and existing memories. */
    private suspend fun extract(job: JsonObject): Pair<List<JsonObject>, JsonObject> {
        val schema = Schema.obj(mapOf("operations" to Schema.array(Schema.obj(mapOf(
            "op" to Schema.enumeration(listOf("add", "update")), "text" to Schema.string(), "kind" to Schema.enumeration(MemoryModel.kinds),
            "category" to Schema.enumeration(MemoryModel.categories), "evidence" to Schema.string(), "id" to Schema.string()), optionalProperties = listOf("kind", "id")))))
        val result = HybridTask.run("memory_learning", MemoryModel.extractionPrompt(job), instruction = str(job, "instruction")!!, cloudModel = str(job, "model")!!, schema = schema,
            validate = { it.jsonObject["operations"] is JsonArray })
        val operations = MemoryModel.parseOperations(result.value.toString(), (job["limits"] as? JsonObject)?.get("facts")?.jsonPrimitive?.intOrNull ?: 5)
        return operations to buildJsonObject { put("source", result.source); put("model", result.model) }
    }
}
