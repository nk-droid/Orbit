package com.orbit.app
import androidx.compose.runtime.*
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.*
import kotlinx.coroutines.tasks.await
import kotlinx.serialization.json.*
import java.net.HttpURLConnection
import java.net.URI
import java.util.UUID
data class NotionHttpResponse(val status: Int, val body: String)
/** The one place bytes leave the device. Tests replace it with the recorded backend contract. */
fun interface NotionTransport { suspend fun send(method: String, path: String, token: String, body: String?): NotionHttpResponse }
/** Who is signed in and a token for them; tests replace it. */
interface NotionSession { fun valid(owner: String): Boolean; suspend fun token(forceRefresh: Boolean): String }
/** Where Notion cards go (TaskCardStore). */
interface NotionCards { fun recordNotion(result: JsonObject, explicit: Boolean = true) }
class FirebaseNotionSession : NotionSession {
    override fun valid(owner: String) = FirebaseAuth.getInstance().currentUser?.let { it.uid == owner && it.isEmailVerified } == true
    override suspend fun token(forceRefresh: Boolean): String = FirebaseAuth.getInstance().currentUser!!.getIdToken(forceRefresh).await().token ?: error("Sign in again.")
}
class HttpNotionTransport : NotionTransport {
    override suspend fun send(method: String, path: String, token: String, body: String?): NotionHttpResponse = withContext(Dispatchers.IO) {
        val connection = URI(BuildConfig.API_BASE_URL + "/notion" + path).toURL().openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false; connection.connectTimeout = 25_000; connection.readTimeout = 25_000
            connection.requestMethod = method
            connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Cache-Control", "no-store")
            if (body != null) { connection.doOutput = true; connection.setRequestProperty("Content-Type", "application/json"); connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) } }
            val code = connection.responseCode
            val text = (if (code in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader(Charsets.UTF_8)?.use { reader ->
                val result = StringBuilder(); val buffer = CharArray(8192)
                while (true) { val count = reader.read(buffer); if (count < 0) break; check(result.length + count <= 600_000) { "Notion response is too large." }; result.append(buffer, 0, count) }; result.toString()
            } ?: "{}"
            NotionHttpResponse(code, text)
        } finally { connection.disconnect() }
    }
}
/** Notion through Orbit's backend (spec: .kiro/specs/notion-integration). Mirrors frontends/web/src/lib/notion.ts. The model can only prepare; approval is a card control. */
class NotionStore(
    private val owner: String, private val cards: NotionCards,
    private val transport: NotionTransport = HttpNotionTransport(), private val session: NotionSession = FirebaseNotionSession(),
    private val scope: CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate),
    private val newId: () -> String = { UUID.randomUUID().toString() },
) {
    var status by mutableStateOf<JsonObject?>(null); private set
    var actions by mutableStateOf<List<JsonObject>>(emptyList()); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf(""); private set
    var selected by mutableStateOf("")
    var authorizationUrl by mutableStateOf(""); private set
    val connections: List<JsonObject> get() = NotionModel.list(status, "connections").mapNotNull { it as? JsonObject }
    val configured get() = NotionModel.flag(status, "configured")
    private var generation = 0
    private var watcher: Job? = null
    private var refreshing = false
    private val watched = mutableSetOf<String>()
    /** Reviews this store returned to the model, by ID, so a group decision sends the digest the card shows. */
    private val reviews = mutableMapOf<String, JsonObject>()
    /** Card-free decisions for an approval group (spec: parallel-tools §4.5). Errors are thrown so one member fails alone. */
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) {
            val row = reviews[member.id] ?: error("This review is no longer on this device.")
            receive(request("/actions/${member.id}/approve", NotionModel.approveBody(row, via)))
        }
        override suspend fun reject(member: GroupMember, via: String) { receive(request("/actions/${member.id}/cancel", buildJsonObject { put("via", via) })) }
    }
    /** The reviews the assistant prepared in one turn. The runtime shares one group across integrations; alone, Notion keeps its own. */
    var group = ApprovalGroup(mapOf("notion" to groupActions))
    /** Late responses after sign-out or an account switch are dropped (generation and owner checks). */
    private fun current(stamp: Int = generation) { check(stamp == generation && session.valid(owner)) { "The Orbit account changed. Open the task again after signing in." } }
    private suspend fun request(path: String, body: JsonObject? = null, retry: Boolean = true): JsonObject {
        val stamp = generation; current(stamp)
        val token = session.token(!retry); current(stamp)
        val response = transport.send(if (body == null) "GET" else "POST", path, token, body?.toString())
        current(stamp)
        val value = runCatching { Json.parseToJsonElement(response.body) as? JsonObject }.getOrNull() ?: JsonObject(emptyMap())
        val detail = value["detail"]
        if (response.status == 401 && retry && NotionModel.text(detail, "code") == null) return request(path, body, false)
        if (response.status !in 200..299) throw NotionException(NotionModel.text(detail, "code"), NotionModel.text(detail, "message") ?: (detail as? JsonPrimitive)?.contentOrNull ?: "This Notion task could not be completed. Refresh its status before trying again.")
        return value
    }
    fun start() { watcher?.cancel(); watcher = scope.launch { while (isActive) { refresh(); delay(4000) } } }
    fun pause() { watcher?.cancel(); watcher = null }
    fun close() { generation++; pause(); scope.cancel(); watched.clear(); reviews.clear(); group.clear(); authorizationUrl = "" }
    /** Status and the pending reviews; `show` puts the accounts card on screen. Reviews are visible on every signed-in device. */
    suspend fun refresh(show: Boolean = false) {
        if (show) cards.recordNotion(buildJsonObject { put("connections", JsonArray(connections)) }, true)
        if (refreshing) return
        refreshing = true; val stamp = generation
        try {
            val value = request("/status"); current(stamp)
            val live = NotionModel.list(value, "connections").mapNotNull { it as? JsonObject }.filter { NotionModel.text(it, "status") == "connected" }
            status = value
            selected = if (live.any { NotionModel.text(it, "id") == selected }) selected else if (live.size == 1) NotionModel.text(live[0], "id") ?: "" else ""
            error = ""
            if (!configured) return
            val pending = request("/actions"); current(stamp)
            val rows = linkedMapOf<String, JsonObject>()
            NotionModel.list(pending, "actions").forEach { (it as? JsonObject)?.let { row -> NotionModel.text(row, "id")?.let { id -> rows[id] = row } } }
            for (id in watched.toList()) if (id !in rows) {
                try { NotionModel.obj(request("/actions/$id"), "action")?.let { rows[id] = it } } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { watched.remove(id) }
            }
            current(stamp); actions = rows.values.toList()
            rows.values.forEach { receive(buildJsonObject { put("action", it) }, false) }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (cause: Exception) { if (show && stamp == generation) error = Plain.of(cause, "Could not load Notion workspaces.") }
        finally { refreshing = false }
    }
    fun showAccounts() { scope.launch { refresh(true) } }
    /** Quiet refresh when the card appears or the app returns to the foreground. */
    fun refreshStatus() { scope.launch { refresh(false) } }
    private fun receive(result: JsonObject, explicit: Boolean = true): JsonObject {
        NotionModel.obj(result, "action")?.let { row -> NotionModel.text(row, "id")?.let { id -> if (NotionModel.text(row, "status") == "executing" || NotionModel.text(row, "status") == "pending" && reviews.containsKey(id)) watched.add(id) else watched.remove(id) } }
        NotionModel.obj(result, "action")?.let { row -> val id = NotionModel.text(row, "id"); if (id != null && !NotionModel.flag(row, "readOnly")) { if (reviews.containsKey(id)) reviews[id] = row; group.settle("notion", id, NotionModel.text(row, "status") ?: ""); group.outcomes?.update("notion", id, NotionModel.text(row, "status") ?: "", NotionModel.member(row).summary, NotionModel.text(row["result"], "message")) } } // decided elsewhere (card, another device, expiry)
        cards.recordNotion(result, explicit)
        return result
    }
    /** The model's `notion` tool. Unknown fields or operations never reach the network. */
    suspend fun tool(args: JsonObject): JsonObject = try {
        val ask = NotionModel.checkModelArgs(args)
        val connectionId = ask.connectionId?.takeIf { it.isNotEmpty() } ?: selected.takeIf { it.isNotEmpty() }
        val body = buildJsonObject {
            put("operation", ask.operation); connectionId?.let { put("connectionId", it) }; ask.intent?.takeIf { it.isNotEmpty() }?.let { put("intent", it) }
            put("params", ask.params); ask.toolName?.takeIf { it.isNotEmpty() }?.let { put("toolName", it) }; put("arguments", ask.arguments)
            ask.taskId?.takeIf { it.isNotEmpty() }?.let { put("taskId", it) }; put("operationId", newId())
        }
        var value = request("/tool", body)
        if (value.containsKey("connections")) { status = value; value = JsonObject(value + ("selectedConnectionId" to JsonPrimitive(selected))) }
        receive(value)
        NotionModel.obj(value, "action")?.let { row -> val id = NotionModel.text(row, "id"); if (id != null && !NotionModel.flag(row, "readOnly") && NotionModel.text(row, "status") == "pending") { reviews[id] = row; watched.add(id); group.outcomes?.track("notion", id); group.add(NotionModel.member(row)) } }
        // The model gets what it needs to talk about the result; tokens and secrets never exist on the client.
        NotionModel.modelView(value)
    } catch (cancelled: CancellationException) { throw cancelled }
    catch (cause: Exception) {
        buildJsonObject {
            put("status", "error"); (cause as? NotionException)?.code?.let { put("code", it) }
            put("error", Plain.of(cause, "Notion task failed. Check its status before retrying."))
        }
    }
    private fun perform(task: suspend () -> Unit): Job {
        if (busy) return Job().also { it.complete() }
        busy = true; error = ""; val stamp = generation
        return scope.launch {
            try { current(stamp); task() } catch (cancelled: CancellationException) { throw cancelled }
            catch (cause: Exception) { if (stamp == generation) error = Plain.of(cause, "Notion task failed. Refresh status before retrying.") }
            finally { if (stamp == generation) busy = false }
        }
    }
    fun acceptDisclosure() = perform { status = request("/disclosure", buildJsonObject { put("version", NotionModel.text(NotionModel.obj(status, "disclosure"), "version")) }) }
    fun connect(connectionId: String? = null, label: String? = null, readOnly: Boolean? = null) = perform {
        authorizationUrl = ""
        val result = request("/connect", buildJsonObject { connectionId?.let { put("connectionId", it) }; label?.let { put("label", it) }; readOnly?.let { put("readOnly", it) } })
        authorizationUrl = NotionModel.safeAuthorizationURL(NotionModel.text(result, "authorizationUrl")) ?: error("Notion returned an unsupported authorization link.")
    }
    fun disconnect(id: String) = perform { request("/connections/$id/disconnect", JsonObject(emptyMap())); refresh(true) }
    fun rename(id: String, label: String) = perform { status = request("/connections/$id/label", buildJsonObject { put("label", label) }) }
    fun setReadOnly(id: String, readOnly: Boolean) = perform { status = request("/connections/$id/read-only", buildJsonObject { put("readOnly", readOnly) }) }
    fun checkConnection(id: String) = perform { request("/connections/$id/check", JsonObject(emptyMap())); refresh() }
    /** Approve sends the digest the card displayed and how the user answered: "card" (button), "voice" or "typed". */
    fun approve(row: JsonObject, via: String = "card"): Job = perform { receive(request("/actions/${NotionModel.text(row, "id")}/approve", NotionModel.approveBody(row, via))) }
    fun cancel(row: JsonObject): Job = perform { receive(request("/actions/${NotionModel.text(row, "id")}/cancel", buildJsonObject { put("via", "card") })) }
    /**
     * The user's own words after the assistant asked: their speech transcript or typed message, never model output. A short
     * yes approves and a short no rejects the pending Notion reviews of the current group; anything else decides nothing.
     * Returns once the decisions have been sent.
     */
    suspend fun hearUser(text: String, via: String): String? = group.hear(text, via)
    fun check(row: JsonObject) = perform { receive(request("/actions/${NotionModel.text(row, "id")}/check", JsonObject(emptyMap()))) }
}
