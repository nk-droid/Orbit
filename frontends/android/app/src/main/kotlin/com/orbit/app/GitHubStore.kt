package com.orbit.app
import androidx.compose.runtime.*
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.*
import kotlinx.coroutines.tasks.await
import kotlinx.serialization.json.*
import java.net.HttpURLConnection
import java.net.URI
import java.util.UUID
data class GitHubHttpResponse(val status: Int, val body: String)
/** The one place bytes leave the device. Tests replace it with the recorded backend contract. */
fun interface GitHubTransport { suspend fun send(method: String, path: String, token: String, body: String?): GitHubHttpResponse }
/** Who is signed in and a token for them; tests replace it. */
interface GitHubSession { fun valid(owner: String): Boolean; suspend fun token(forceRefresh: Boolean): String }
/** Where GitHub cards go (TaskCardStore). */
interface GitHubCards { fun recordGitHub(result: JsonObject, explicit: Boolean = true) }
class FirebaseGitHubSession : GitHubSession {
    override fun valid(owner: String) = FirebaseAuth.getInstance().currentUser?.let { it.uid == owner && it.isEmailVerified } == true
    override suspend fun token(forceRefresh: Boolean): String = FirebaseAuth.getInstance().currentUser!!.getIdToken(forceRefresh).await().token ?: error("Sign in again.")
}
class HttpGitHubTransport : GitHubTransport {
    override suspend fun send(method: String, path: String, token: String, body: String?): GitHubHttpResponse = withContext(Dispatchers.IO) {
        val connection = URI(BuildConfig.API_BASE_URL + "/github" + path).toURL().openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false; connection.connectTimeout = 25_000; connection.readTimeout = 25_000
            connection.requestMethod = method
            connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Cache-Control", "no-store")
            if (body != null) { connection.doOutput = true; connection.setRequestProperty("Content-Type", "application/json"); connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) } }
            val code = connection.responseCode
            val text = (if (code in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader(Charsets.UTF_8)?.use { reader ->
                val result = StringBuilder(); val buffer = CharArray(8192)
                while (true) { val count = reader.read(buffer); if (count < 0) break; check(result.length + count <= 600_000) { "GitHub response is too large." }; result.append(buffer, 0, count) }; result.toString()
            } ?: "{}"
            GitHubHttpResponse(code, text)
        } finally { connection.disconnect() }
    }
}
/** GitHub through Orbit's backend (spec: .kiro/specs/github-integration). Mirrors frontends/web/src/lib/github.ts. The model can only prepare; approval is a card control. */
class GitHubStore(
    private val owner: String, private val cards: GitHubCards,
    private val transport: GitHubTransport = HttpGitHubTransport(), private val session: GitHubSession = FirebaseGitHubSession(),
    private val scope: CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate),
    private val newId: () -> String = { UUID.randomUUID().toString() },
) {
    var status by mutableStateOf<JsonObject?>(null); private set
    var actions by mutableStateOf<List<JsonObject>>(emptyList()); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf(""); private set
    var selected by mutableStateOf("")
    var authorizationUrl by mutableStateOf(""); private set
    val connections: List<JsonObject> get() = GitHubModel.list(status, "connections").mapNotNull { it as? JsonObject }
    val configured get() = GitHubModel.flag(status, "configured")
    private var generation = 0
    private var watcher: Job? = null
    private var refreshing = false
    private val watched = mutableSetOf<String>()
    private val reviews = mutableMapOf<String, JsonObject>()
    /** The shared approval group (spec: parallel-tools §4.5), set by the runtime. */
    var group: ApprovalGroup? = null
    /** Card-free decisions for the group. A change that needs its repository name is approved only by the typed name. Errors are thrown so one member fails alone. */
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) {
            val row = reviews[member.id] ?: error("This change is no longer on this device.")
            // A change that needs the repository name is approved only by the message the user typed, which the group already matched.
            if (GitHubModel.flag(row, "requiresTypedConfirmation") && (member.confirmText == null || via != "typed" && via != "card")) error("Type the repository name to confirm.")
            receive(request("/actions/${member.id}/approve", GitHubModel.approveBody(row, member.confirmText, via)))
        }
        override suspend fun reject(member: GroupMember, via: String) { receive(request("/actions/${member.id}/cancel", buildJsonObject { put("via", via) })) }
    }
    /** Late responses after sign-out or an account switch are dropped (generation and owner checks). */
    private fun current(stamp: Int = generation) { check(stamp == generation && session.valid(owner)) { "The Orbit account changed. Open the task again after signing in." } }
    private suspend fun request(path: String, body: JsonObject? = null, retry: Boolean = true): JsonObject {
        val stamp = generation; current(stamp)
        val token = session.token(!retry); current(stamp)
        val response = transport.send(if (body == null) "GET" else "POST", path, token, body?.toString())
        current(stamp)
        val value = runCatching { Json.parseToJsonElement(response.body) as? JsonObject }.getOrNull() ?: JsonObject(emptyMap())
        val detail = value["detail"]
        if (response.status == 401 && retry && GitHubModel.text(detail, "code") == null) return request(path, body, false)
        if (response.status !in 200..299) throw GitHubException(GitHubModel.text(detail, "code"), GitHubModel.text(detail, "message") ?: (detail as? JsonPrimitive)?.contentOrNull ?: "This GitHub task could not be completed. Refresh its status before trying again.")
        return value
    }
    fun start() { watcher?.cancel(); watcher = scope.launch { while (isActive) { refresh(); delay(4000) } } }
    fun pause() { watcher?.cancel(); watcher = null }
    fun close() { generation++; pause(); scope.cancel(); watched.clear(); reviews.clear(); authorizationUrl = "" }
    /** Status and the pending reviews; `show` puts the accounts card on screen. Reviews are visible on every signed-in device. */
    suspend fun refresh(show: Boolean = false) {
        if (show) cards.recordGitHub(buildJsonObject { put("connections", JsonArray(connections)) }, true)
        if (refreshing) return
        refreshing = true; val stamp = generation
        try {
            val fetched = request(if (show) "/status?installations=true" else "/status"); current(stamp)
            val value = if (show) fetched else GitHubModel.carryInstallations(status, fetched)
            val live = GitHubModel.list(value, "connections").mapNotNull { it as? JsonObject }.filter { GitHubModel.text(it, "status") == "connected" }
            status = value
            selected = if (live.any { GitHubModel.text(it, "id") == selected }) selected else if (live.size == 1) GitHubModel.text(live[0], "id") ?: "" else ""
            error = ""
            if (!configured) return
            val pending = request("/actions"); current(stamp)
            val rows = linkedMapOf<String, JsonObject>()
            GitHubModel.list(pending, "actions").forEach { (it as? JsonObject)?.let { row -> GitHubModel.text(row, "id")?.let { id -> rows[id] = row } } }
            for (id in watched.toList()) if (id !in rows) {
                try { GitHubModel.obj(request("/actions/$id"), "action")?.let { rows[id] = it } } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { watched.remove(id) }
            }
            current(stamp); actions = rows.values.toList()
            rows.values.forEach { receive(buildJsonObject { put("action", it) }, false) }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (cause: Exception) { if (show && stamp == generation) error = Plain.of(cause, "Could not load GitHub accounts.") }
        finally { refreshing = false }
    }
    fun showAccounts() { scope.launch { refresh(true) } }
    /** Quiet refresh when the card appears or the app returns to the foreground. */
    fun refreshStatus() { scope.launch { refresh(false) } }
    private fun receive(result: JsonObject, explicit: Boolean = true): JsonObject {
        GitHubModel.obj(result, "action")?.let { row -> GitHubModel.text(row, "id")?.let { id -> if (GitHubModel.text(row, "status") == "executing" || GitHubModel.text(row, "status") == "pending" && reviews.containsKey(id)) watched.add(id) else watched.remove(id) } }
        GitHubModel.obj(result, "action")?.let { row -> val id = GitHubModel.text(row, "id"); if (id != null && !GitHubModel.flag(row, "readOnly")) { if (reviews.containsKey(id)) reviews[id] = row; group?.settle("github", id, GitHubModel.text(row, "status") ?: ""); group?.outcomes?.update("github", id, GitHubModel.text(row, "status") ?: "", GitHubModel.member(row).summary, GitHubModel.text(row["result"], "message")) } }
        cards.recordGitHub(result, explicit)
        return result
    }
    /** The model's `github` tool. Unknown fields or operations never reach the network. */
    suspend fun tool(args: JsonObject): JsonObject = try {
        val ask = GitHubModel.checkModelArgs(args)
        val connectionId = ask.connectionId?.takeIf { it.isNotEmpty() } ?: selected.takeIf { it.isNotEmpty() }
        val body = buildJsonObject {
            put("operation", ask.operation); connectionId?.let { put("connectionId", it) }; ask.intent?.takeIf { it.isNotEmpty() }?.let { put("intent", it) }
            put("params", ask.params); ask.toolName?.takeIf { it.isNotEmpty() }?.let { put("toolName", it) }; put("arguments", ask.arguments)
            ask.taskId?.takeIf { it.isNotEmpty() }?.let { put("taskId", it) }; put("operationId", newId())
        }
        var value = request("/tool", body)
        if (value.containsKey("connections")) { status = value; value = JsonObject(value + ("selectedConnectionId" to JsonPrimitive(selected))) }
        receive(value)
        GitHubModel.obj(value, "action")?.let { row -> val id = GitHubModel.text(row, "id"); if (id != null && !GitHubModel.flag(row, "readOnly") && GitHubModel.text(row, "status") == "pending") { reviews[id] = row; watched.add(id); group?.outcomes?.track("github", id); group?.add(GitHubModel.member(row)) } }
        // The model gets what it needs to talk about the result; tokens and secrets never exist on the client.
        GitHubModel.modelView(value)
    } catch (cancelled: CancellationException) { throw cancelled }
    catch (cause: Exception) {
        buildJsonObject {
            put("status", "error"); (cause as? GitHubException)?.code?.let { put("code", it) }
            put("error", Plain.of(cause, "GitHub task failed. Check its status before retrying."))
        }
    }
    private fun perform(task: suspend () -> Unit): Job {
        if (busy) return Job().also { it.complete() }
        busy = true; error = ""; val stamp = generation
        return scope.launch {
            try { current(stamp); task() } catch (cancelled: CancellationException) { throw cancelled }
            catch (cause: Exception) { if (stamp == generation) error = Plain.of(cause, "GitHub task failed. Refresh status before retrying.") }
            finally { if (stamp == generation) busy = false }
        }
    }
    fun acceptDisclosure() = perform { status = request("/disclosure", buildJsonObject { put("version", GitHubModel.text(GitHubModel.obj(status, "disclosure"), "version")) }) }
    fun connect(connectionId: String? = null, label: String? = null, readOnly: Boolean? = null) = perform {
        authorizationUrl = ""
        val result = request("/connect", buildJsonObject { connectionId?.let { put("connectionId", it) }; label?.let { put("label", it) }; readOnly?.let { put("readOnly", it) } })
        authorizationUrl = GitHubModel.safeAuthorizationURL(GitHubModel.text(result, "authorizationUrl")) ?: error("GitHub returned an unsupported authorization link.")
    }
    fun disconnect(id: String) = perform { request("/connections/$id/disconnect", JsonObject(emptyMap())); refresh(true) }
    fun rename(id: String, label: String) = perform { status = request("/connections/$id/label", buildJsonObject { put("label", label) }) }
    fun setReadOnly(id: String, readOnly: Boolean) = perform { status = request("/connections/$id/read-only", buildJsonObject { put("readOnly", readOnly) }) }
    /** Card controls only. Approve sends the digest the card displayed and, for high-tier actions, what the user typed. */
    fun approve(row: JsonObject, typed: String? = null) = perform { receive(request("/actions/${GitHubModel.text(row, "id")}/approve", GitHubModel.approveBody(row, typed, "card"))) }
    fun cancel(row: JsonObject) = perform { receive(request("/actions/${GitHubModel.text(row, "id")}/cancel", buildJsonObject { put("via", "card") })) }
    fun check(row: JsonObject) = perform { receive(request("/actions/${GitHubModel.text(row, "id")}/check", JsonObject(emptyMap()))) }
}
