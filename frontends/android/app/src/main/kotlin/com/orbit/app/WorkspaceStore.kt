package com.orbit.app

import androidx.compose.runtime.*
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.*
import kotlinx.coroutines.tasks.await
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.util.UUID

val googleServiceLabels = linkedMapOf("gmail" to "Gmail", "chat" to "Google Chat", "calendar" to "Google Calendar", "docs" to "Google Docs", "sheets" to "Google Sheets", "drive" to "Google Drive")
fun safeGoogleURL(raw: String, authorization: Boolean = false): String? = runCatching {
    val url = URI(raw)
    val hosts = if (authorization) listOf("accounts.google.com") else listOf("accounts.google.com", "myaccount.google.com", "workspace.google.com", "console.cloud.google.com")
    raw.takeIf { url.scheme == "https" && url.port in listOf(-1, 443) && url.userInfo == null && url.host in hosts }
}.getOrNull()
/** A Google review as an approval-group member: a spoken or typed yes works; a Gmail send has its own question and is decided by a yes only when alone in its group. */
fun googleMember(row: JSONObject): GroupMember {
    fun JSONObject?.str(key: String): String? = if (this == null || isNull(key)) null else optString(key).takeIf { it.isNotEmpty() }
    val preview = row.optJSONObject("preview") ?: JSONObject()
    val target = preview.optJSONObject("emailPreview").str("subject") ?: preview.optJSONObject("chatPreview").str("space") ?: preview.str("title")
    val summary = preview.str("summary") ?: "${googleServiceLabels[row.optString("service")] ?: "Google"} change (${row.optString("tool").replace('_', ' ')})"
    return GroupMember("google", row.optString("id"), summary, listOfNotNull(target), voice = true, tap = row.optString("tool") != "gmail.send" && row.optJSONObject("confirmation") == null,
        expiresAt = row.optDouble("expiresAt").takeIf { !it.isNaN() }, ownQuestion = row.optString("tool") == "gmail.send")
}
/** The question for a Google review: the backend's own, else built from confirmations.json. */
fun googleApprovalPrompt(row: JSONObject): String {
    val rowJson = kotlinx.serialization.json.Json.parseToJsonElement(row.toString()) as kotlinx.serialization.json.JsonObject
    Confirmations.backendPrompt(rowJson)?.let { return it }
    val preview = row.optJSONObject("preview")
    if (row.optString("tool") == "gmail.send") {
        val mail = preview?.optJSONObject("emailPreview")
        fun list(key: String) = mail?.optJSONArray(key)?.let { array -> (0 until array.length()).map { array.optString(it) } } ?: mail?.optString(key)?.takeIf { it.isNotEmpty() }?.let { listOf(it) } ?: emptyList()
        return Confirmations.prompt("gmailSend", "recipients" to (list("to") + list("cc")).joinToString(", "))
    }
    return Confirmations.single(googleMember(row).summary)
}
/** A Google confirmation (elicitation) form with no required fields can be answered yes or no; forms that need values and links stay on the card. */
fun googleConfirmationVoice(row: JSONObject): Boolean {
    val confirmation = row.optJSONObject("confirmation") ?: return false
    if (confirmation.optString("mode") == "url") return false
    val required = confirmation.optJSONObject("requestedSchema")?.optJSONArray("required")
    return required == null || required.length() == 0
}
class WorkspaceStore(private val owner: String, private val cards: TaskCardStore) {
    var status by mutableStateOf(JSONObject()); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf(""); private set
    var selected by mutableStateOf("")
    var authorizationUrl by mutableStateOf(""); private set
    var authorizationServices by mutableStateOf<List<String>>(emptyList()); private set
    val connections get() = status.optJSONArray("connections")?.objects() ?: emptyList()
    val configured get() = status.optBoolean("configured")
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var generation = 0
    private var watcher: Job? = null
    private var refreshing = false
    private val watched = mutableSetOf<String>()
    private val reviews = mutableMapOf<String, JSONObject>()
    /** Group member ID of a Google confirmation form -> (its action row, the challenge it answers). */
    private val confirmations = mutableMapOf<String, Pair<JSONObject, String>>()
    /** The shared approval group (spec: parallel-tools §4.5), set by the runtime. */
    var group: ApprovalGroup? = null
    /** Card-free decisions for the group. A Gmail send (10 s undo) stays on its own card. Errors are thrown so one member fails alone. */
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) {
            confirmations[member.id]?.let { (row, challenge) -> receive(request("/workspace/actions/${row.getString("id")}/confirm", JSONObject().put("challengeId", challenge).put("choice", "accept").put("content", JSONObject()).put("via", via))); return }
            val row = reviews[member.id] ?: error("This change is no longer on this device.")
            receive(request("/workspace/actions/${member.id}/approve", JSONObject().put("digest", row.getString("digest")).put("via", via)))
        }
        override suspend fun reject(member: GroupMember, via: String) {
            confirmations[member.id]?.let { (row, challenge) -> receive(request("/workspace/actions/${row.getString("id")}/confirm", JSONObject().put("challengeId", challenge).put("choice", "decline").put("content", JSONObject()).put("via", via))); return }
            receive(request("/workspace/actions/${member.id}/cancel", JSONObject().put("via", via)))
        }
    }
    private fun current(stamp: Int = generation) { check(stamp == generation && FirebaseAuth.getInstance().currentUser?.let { it.uid == owner && it.isEmailVerified } == true) { "The Orbit account changed. Open the task again after signing in." } }
    private suspend fun request(path: String, body: JSONObject? = null, retry: Boolean = true): JSONObject {
        val stamp = generation; current(stamp)
        val token = FirebaseAuth.getInstance().currentUser!!.getIdToken(!retry).await().token ?: error("Sign in again.")
        current(stamp)
        val (code, result) = withContext(Dispatchers.IO) {
            val connection = URI(BuildConfig.API_BASE_URL + path).toURL().openConnection() as HttpURLConnection
            try {
                connection.instanceFollowRedirects = false; connection.connectTimeout = 25_000; connection.readTimeout = 25_000
                connection.requestMethod = if (body == null) "GET" else "POST"
                connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Cache-Control", "no-store")
                if (body != null) { connection.doOutput = true; connection.setRequestProperty("Content-Type", "application/json"); connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) } }
                val code = connection.responseCode
                val text = (if (code in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader(Charsets.UTF_8)?.use { reader ->
                    val result = StringBuilder(); val buffer = CharArray(8192)
                    while (true) { val count = reader.read(buffer); if (count < 0) break; check(result.length + count <= 600_000) { "Google task response is too large." }; result.append(buffer, 0, count) }; result.toString()
                } ?: "{}"
                code to JSONObject(text)
            } finally { connection.disconnect() }
        }
        current(stamp)
        if (code == 401 && retry && result.optJSONObject("detail")?.has("code") != true) return request(path, body, false)
        check(code in 200..299) { result.optJSONObject("detail")?.optString("message") ?: (result.opt("detail") as? String) ?: "This Google task could not be completed. Refresh its status before trying again." }
        return result
    }
    /** A file preview's content: image/PDF bytes, or the rich-text `doc` JSON. Card-only; never logged, stored or sent to the model. */
    sealed class PreviewContent { class Bytes(val contentType: String, val data: ByteArray) : PreviewContent(); class Doc(val json: JSONObject) : PreviewContent() }
    /** A user tap only (no model tool): POST /files/preview for a Gmail attachment. */
    suspend fun previewFile(body: kotlinx.serialization.json.JsonObject): GoogleModel.FilePreview {
        val result = request("/files/preview", JSONObject(body.toString()))
        return GoogleModel.filePreview(Json.parseToJsonElement((result.optJSONObject("preview") ?: error("This file can't be previewed.")).toString())) ?: error("This file can't be previewed.")
    }
    suspend fun previewContent(previewId: String): PreviewContent {
        check(Regex("[A-Za-z0-9_-]{1,128}").matches(previewId)) { "This file can't be previewed." }
        val stamp = generation; current(stamp)
        val token = FirebaseAuth.getInstance().currentUser!!.getIdToken(false).await().token ?: error("Sign in again.")
        current(stamp)
        val (code, type, bytes) = withContext(Dispatchers.IO) {
            val connection = URI(BuildConfig.API_BASE_URL + "/files/preview/$previewId").toURL().openConnection() as HttpURLConnection
            try {
                connection.instanceFollowRedirects = false; connection.connectTimeout = 25_000; connection.readTimeout = 30_000
                connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Cache-Control", "no-store")
                val code = connection.responseCode
                val stream = (if (code in 200..299) connection.inputStream else connection.errorStream)
                val out = java.io.ByteArrayOutputStream(); val buffer = ByteArray(16384)
                stream?.use { input -> while (true) { val n = input.read(buffer); if (n < 0) break; check(out.size() + n <= 21 * 1024 * 1024) { "This file is larger than 20 MB, so it can't be previewed. Open it in Google instead." }; out.write(buffer, 0, n) } }
                Triple(code, connection.contentType.orEmpty().substringBefore(';').trim().lowercase(), out.toByteArray())
            } finally { connection.disconnect() }
        }
        current(stamp)
        check(code in 200..299) { GoogleModel.previewError(String(bytes, Charsets.UTF_8)) }
        return if (type == "application/json") PreviewContent.Doc(JSONObject(String(bytes, Charsets.UTF_8))) else PreviewContent.Bytes(type, bytes)
    }
    fun start() { watcher?.cancel(); watcher = scope.launch { while (isActive) { refresh(); delay(4000) } } }
    fun pause() { watcher?.cancel(); watcher = null }
    fun close() { generation++; pause(); scope.cancel(); watched.clear(); reviews.clear(); confirmations.clear(); authorizationUrl = "" }
    suspend fun refresh(show: Boolean = false, reportErrors: Boolean = show) {
        if (show) cards.recordWorkspace(if (status.has("connections")) status else JSONObject().put("connections", org.json.JSONArray()))
        if (refreshing) { if (show && status.has("connections")) cards.recordWorkspace(status); return }
        refreshing = true; val stamp = generation
        try {
            val value = request("/workspace/status"); current(stamp); status = value; error = ""
            if (connections.none { it.optString("id") == selected }) selected = if (connections.size == 1) connections.first().optString("id") else ""
            if (show) cards.recordWorkspace(value)
            if (!configured) return
            val tasks = request("/workspace/actions").optJSONArray("actions")?.objects() ?: emptyList()
            val rows = tasks.associateBy { it.optString("id") }.toMutableMap()
            watched.toList().filter { it !in rows }.forEach { id ->
                try { request("/workspace/actions/$id").optJSONObject("action")?.let { rows[id] = it } } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { watched.remove(id) }
            }
            current(stamp); rows.values.forEach { receive(JSONObject().put("action", it), show) }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (cause: Exception) { if (reportErrors && stamp == generation) error = Plain.of(cause, "Could not load Google accounts.") }
        finally { refreshing = false }
    }
    fun showAccounts() { scope.launch { refresh(true) } }
    fun refreshSetup() { scope.launch { refresh(false, true) } }
    private fun receive(value: JSONObject, explicit: Boolean = true): JSONObject {
        value.optJSONObject("action")?.let { row -> if (row.optString("status") in listOf("executing", "confirmation_required", "sending_scheduled", "sending") || row.optString("status") == "pending" && reviews.containsKey(row.optString("id"))) watched.add(row.getString("id")) else watched.remove(row.getString("id")) }
        value.optJSONObject("action")?.let { row -> val id = row.optString("id"); if (id.isNotEmpty() && !row.optBoolean("readOnly")) { if (reviews.containsKey(id)) reviews[id] = row; group?.settle("google", id, row.optString("status")); group?.outcomes?.update("google", id, row.optString("status"), googleMember(row).summary, row.optJSONObject("result")?.optString("message")); trackConfirmation(row) } }
        cards.recordWorkspace(value, explicit)
        val card = value.optJSONObject("card")
        if (card != null && explicit) {
            val data = kotlinx.serialization.json.Json.parseToJsonElement(card.toString()).let { it as kotlinx.serialization.json.JsonObject }
            when (card.optString("kind")) {
                "mail_list" -> cards.recordGoogle("mail_list", "Mail · ${value.optString("account", "Gmail")}", data)
                "mail_thread" -> cards.recordGoogle("mail_thread", GoogleModel.text((data["messages"] as? kotlinx.serialization.json.JsonArray)?.firstOrNull(), "subject") ?: "Email", data)
                "chat_messages" -> cards.recordGoogle("chat_messages", "Chat messages", data)
            }
        }
        return value
    }
    /** A Google confirmation form that needs no values joins the group so a yes or no answers it; one that is answered or gone settles. */
    private fun trackConfirmation(row: JSONObject) {
        val id = row.optString("id")
        if (row.optString("status") == "confirmation_required" && googleConfirmationVoice(row)) {
            val challenge = row.getJSONObject("confirmation").optString("challengeId"); val key = "confirm:$challenge"
            if (confirmations[key] == null) { confirmations[key] = row to challenge; group?.add(GroupMember("google", key, Confirmations.sentence(row.getJSONObject("confirmation").optString("message").ifBlank { "Google needs a confirmation" }), listOfNotNull(googleServiceLabels[row.optString("service")]), voice = true, tap = false)) }
        } else confirmations.entries.filter { it.value.first.optString("id") == id }.map { it.key }.forEach { key -> confirmations.remove(key); group?.settle("google", key, "done") }
    }
    suspend fun tool(args: JSONObject): JSONObject = try {
        GoogleModel.checkWorkspaceArgs(kotlinx.serialization.json.Json.parseToJsonElement(args.toString()) as kotlinx.serialization.json.JsonObject)
        val arguments = if (args.has("argumentsJson")) { val raw = args.get("argumentsJson"); check(raw is String && raw.toByteArray().size <= 64000) { "The tool arguments must be a valid JSON object written as text, up to 64,000 bytes." }; JSONObject(raw) } else JSONObject()
        val body = JSONObject().put("operation", args.getString("operation")).put("arguments", arguments).put("operationId", UUID.randomUUID().toString())
        listOf("service", "connectionId", "toolName", "taskId").forEach { key -> if (args.has(key)) body.put(key, args.get(key)) }
        if (!body.has("connectionId") && selected.isNotEmpty()) body.put("connectionId", selected)
        if (args.optString("operation") == "intent") {
            body.put("intent", args.getString("intent"))
            val params = if (args.has("paramsJson")) JSONObject(args.getString("paramsJson")) else JSONObject()
            if (body.has("connectionId") && !params.has("connectionId")) params.put("connectionId", body.get("connectionId"))
            body.put("params", params)
        }
        val value = request("/workspace/tool", body)
        if (value.has("connections")) { status = value; value.put("selectedConnectionId", selected) }
        value.optJSONObject("action")?.let { row -> val id = row.optString("id"); if (id.isNotEmpty() && !row.optBoolean("readOnly") && row.optString("status") == "pending") { reviews[id] = row; watched.add(id); group?.outcomes?.track("google", id); group?.add(googleMember(row)) } }
        val shown = receive(value)
        value.optJSONObject("action")?.takeIf { row -> row.optString("id").isNotEmpty() && !row.optBoolean("readOnly") && row.optString("status") == "pending" }?.let { row ->
            shown.put("reviewId", row.optString("id")).put("approvalPrompt", googleApprovalPrompt(row)).put("message", Confirmations.message)
        }
        if (shown.optJSONObject("action")?.optJSONObject("result")?.has("view") == true) JSONObject(GoogleModel.withoutView(kotlinx.serialization.json.Json.parseToJsonElement(shown.toString()) as kotlinx.serialization.json.JsonObject).toString()) else shown
    } catch (cancelled: CancellationException) { throw cancelled }
    catch (cause: Exception) { JSONObject().put("status", "error").put("error", Plain.of(cause, "Google task failed. Check its status before retrying.")) }
    private fun perform(operation: suspend () -> Unit) {
        if (busy) return
        busy = true; error = ""; val stamp = generation
        scope.launch { try { current(stamp); operation() } catch (cancelled: CancellationException) { throw cancelled } catch (cause: Exception) { if (stamp == generation) error = Plain.of(cause, "Google task failed. Refresh status before retrying.") } finally { if (stamp == generation) busy = false } }
    }
    fun connect(services: List<String>, id: String? = null) = perform { prepareConnection(services, id) }
    private suspend fun prepareConnection(services: List<String>, id: String?) {
        authorizationUrl = ""; authorizationServices = services.toList()
        val body = JSONObject().put("services", org.json.JSONArray(services)); if (id != null) body.put("connectionId", id)
        val value = request("/google/connect", body)
        authorizationUrl = safeGoogleURL(value.getString("authorizationUrl"), true) ?: error("Google returned an unsupported authorization link.")
    }
    suspend fun connectForSetup(services: List<String>): JSONObject {
        if (busy) return JSONObject().put("status", "busy").put("message", "A Google account operation is already running. Wait for its result.")
        busy = true; error = ""; val stamp = generation
        return try {
            current(stamp); prepareConnection(services, null)
            JSONObject().put("status", "awaiting_google_consent").put("consentGranted", false).put("message", "The Google connection is ready. Use Continue with Google, choose your account, grant access, then return here. Orbit checks the actual connection status.")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (cause: Exception) {
            val message = Plain.of(cause, "Google did not return an authorization link.")
            if (stamp == generation) error = message
            JSONObject().put("status", "error").put("error", message)
        } finally { if (stamp == generation) busy = false }
    }
    fun acceptDisclosure() = perform { status = request("/google/disclosure", JSONObject().put("version", status.optJSONObject("disclosure")?.optString("version"))) }
    fun checkSend(row: JSONObject) = perform { receive(request("/workspace/actions/${row.getString("id")}/check", JSONObject())) }
    fun disconnect(id: String) = perform { request("/google/connections/$id/disconnect", JSONObject()); refresh(true) }
    fun rename(id: String, label: String) = perform { request("/google/connections/$id/label", JSONObject().put("label", label)); refresh(true) }
    /** A card action, never a model tool: prepare a new review with the rewritten text (new operation ID and digest), then cancel the old one. */
    suspend fun rewrite(row: JSONObject, text: String) {
        val target = GoogleModel.rewriteTarget(Json.parseToJsonElement(row.toString()).jsonObject)
        check(target != null && row.optString("status") == "pending") { "Only a draft that is still waiting for review can be rewritten." }
        val stamp = generation; current(stamp)
        val params = JSONObject(target.params(text).toString()); row.optString("connectionId").takeIf { it.isNotBlank() }?.let { params.put("connectionId", it) }
        val result = receive(request("/workspace/tool", JSONObject().put("operation", "intent").put("intent", target.intent).put("operationId", java.util.UUID.randomUUID().toString()).put("params", params)))
        val fresh = result.optJSONObject("action")?.optString("id")
        if (!fresh.isNullOrBlank() && fresh != row.getString("id")) receive(request("/workspace/actions/${row.getString("id")}/cancel", JSONObject()))
    }
    fun action(row: JSONObject, operation: String) = perform {
        check(operation in listOf("approve", "cancel"))
        receive(request("/workspace/actions/${row.getString("id")}/$operation", if (operation == "approve") JSONObject().put("digest", row.getString("digest")).put("via", "card") else JSONObject().put("via", "card")))
    }
    fun confirm(row: JSONObject, choice: String, content: JSONObject = JSONObject()) = perform {
        val challenge = row.getJSONObject("confirmation").getString("challengeId")
        receive(request("/workspace/actions/${row.getString("id")}/confirm", JSONObject().put("challengeId", challenge).put("choice", choice).put("content", content).put("via", "card")))
    }
}
