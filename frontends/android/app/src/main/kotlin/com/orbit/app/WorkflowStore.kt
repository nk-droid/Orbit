package com.orbit.app

import androidx.compose.runtime.*
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.*
import kotlinx.coroutines.tasks.await
import kotlinx.serialization.json.*
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.time.ZoneId
import java.util.UUID

/** Client for /api/workflows. The assistant drafts and runs; saving, approving, choosing and private values exist only on the cards. */
class WorkflowStore(private val owner: String, private val cards: TaskCardStore, private val device: (JSONObject) -> JSONObject) {
    var workflows by mutableStateOf<List<JsonObject>>(emptyList()); private set
    var drafts by mutableStateOf<Map<String, JsonObject>>(emptyMap()); private set
    var runs by mutableStateOf<Map<String, JsonObject>>(emptyMap()); private set
    /** Per run: the actions awaiting approval, plus the batch (id and digest) when the form is reviewed as one. */
    var reviews by mutableStateOf<Map<String, Pair<JsonObject?, List<JsonObject>>>>(emptyMap()); private set
    var documents by mutableStateOf<List<JsonObject>>(emptyList()); private set
    /** Names of drafts saved in this session, for their cards. */
    var saved by mutableStateOf<Map<String, String>>(emptyMap()); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf(""); private set
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var generation = 0
    private var watcher: Job? = null
    private var polling = false
    private val devicePaths = mutableSetOf<String>()
    private val shownCards = mutableSetOf<String>()

    /** The shared approval group, set by the runtime. */
    var group: ApprovalGroup? = null
    /** Card-free decisions for the group: saving a draft by the user's own yes, or discarding it by their no. Errors are thrown so one member fails alone. */
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) { storeDraft(member.id, via) }
        override suspend fun reject(member: GroupMember, via: String) { dropDraft(member.id) }
    }
    private fun current(stamp: Int = generation) { check(stamp == generation && FirebaseAuth.getInstance().currentUser?.let { it.uid == owner && it.isEmailVerified } == true) { "The Orbit account changed. Sign in again to use workflows." } }
    private class Failure(message: String, val detail: JsonObject?) : Exception(message)
    private suspend fun request(path: String, body: JsonObject? = null, prefix: String = "/workflows", retry: Boolean = true): JsonObject {
        val stamp = generation; current(stamp)
        val token = FirebaseAuth.getInstance().currentUser!!.getIdToken(!retry).await().token ?: error("Sign in again.")
        current(stamp)
        val (code, text) = withContext(Dispatchers.IO) {
            val connection = URI(BuildConfig.API_BASE_URL + prefix + path).toURL().openConnection() as HttpURLConnection
            try {
                connection.instanceFollowRedirects = false; connection.connectTimeout = 25_000; connection.readTimeout = 60_000
                connection.requestMethod = if (body == null) "GET" else "POST"
                connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Cache-Control", "no-store")
                if (body != null) { connection.doOutput = true; connection.setRequestProperty("Content-Type", "application/json"); connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) } }
                val code = connection.responseCode
                val text = (if (code in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader(Charsets.UTF_8)?.use { reader ->
                    val result = StringBuilder(); val buffer = CharArray(8192)
                    while (true) { val count = reader.read(buffer); if (count < 0) break; check(result.length + count <= 2_000_000) { "Workflow response is too large." }; result.append(buffer, 0, count) }; result.toString()
                } ?: "{}"
                code to text
            } finally { connection.disconnect() }
        }
        current(stamp)
        val value = Json.parseToJsonElement(text).jsonObject
        if (code == 401 && retry) return request(path, body, prefix, false)
        if (code !in 200..299) { val detail = value["detail"] as? JsonObject; throw Failure(WorkflowModel.text(detail, "message") ?: "The workflow request failed. Check the card before retrying.", detail) }
        return value
    }

    fun start() {
        watcher?.cancel()
        watcher = scope.launch { while (isActive) { delay(2000); poll() } }
    }
    fun pause() { watcher?.cancel(); watcher = null }
    fun close() { generation++; pause(); scope.cancel(); drafts = emptyMap(); runs = emptyMap(); reviews = emptyMap(); saved = emptyMap(); workflows = emptyList() }

    // ----- trusted card projection -----
    private suspend fun keepDraft(value: JsonObject, show: Boolean = true) {
        val id = WorkflowModel.text(value, "id") ?: return
        val view = if (value.containsKey("digest")) value else request("/drafts/$id")
        drafts = drafts + (id to view)
        val definition = view["definition"] as? JsonObject
        if (show) cards.recordWorkflow("draft", id, "Save workflow: ${WorkflowModel.text(definition, "name")}", if ((view["errors"] as? JsonArray).isNullOrEmpty()) "ready" else "needs_review")
    }
    private suspend fun keepRun(run: JsonObject, show: Boolean = true) {
        val id = WorkflowModel.text(run, "id") ?: return
        runs = runs + (id to run)
        cards.recordWorkflow("run", id, WorkflowModel.text(run, "workflow") ?: "Workflow", WorkflowModel.text(run, "status") ?: "", show)
        (run["cards"] as? JsonArray)?.map { it.jsonObject }?.forEach { card ->
            val key = "$id:${WorkflowModel.text(card, "path")}"
            if (shownCards.add(key)) cards.present(JSONObject(JsonObject(card.filterKeys { it in listOf("kind", "title", "body", "items", "chart") }).toString()))
        }
        val waiting = WorkflowModel.waiting(run)
        if (WorkflowModel.text(waiting, "status") == "waiting_approval") runCatching {
            val batch = WorkflowModel.text(waiting, "batch")
            reviews = reviews + (id to if (batch != null) request("/batches/$batch", prefix = "/browser").let { it to (it["actions"] as JsonArray).map { a -> a.jsonObject } }
                else null to ((waiting!!["actions"] as? JsonArray)?.map { request("/actions/${it.jsonPrimitive.content}", prefix = "/browser").getValue("action").jsonObject } ?: emptyList()))
        }
    }
    private suspend fun poll() {
        if (polling || runs.values.none { WorkflowModel.text(it, "status") in WorkflowModel.activeStatuses }) return
        polling = true
        try {
            (request("/runs")["runs"] as? JsonArray)?.forEach { keepRun(it.jsonObject, false) }
            runDeviceSteps()
        } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) {} finally { polling = false }
    }
    /** Device steps run with the same Chrome executor the assistant uses and are never reported as new activity. */
    private suspend fun runDeviceSteps() {
        (request("/device-steps")["steps"] as? JsonArray)?.map { it.jsonObject }?.forEach { step ->
            val runId = WorkflowModel.text(step, "runId") ?: return@forEach; val path = WorkflowModel.text(step, "path") ?: return@forEach
            val call = step["request"] as? JsonObject
            if (!devicePaths.add("$runId:$path") || WorkflowModel.text(call, "tool") != "open_chrome") return@forEach
            val result = device(JSONObject((call!!["args"] as? JsonObject ?: JsonObject(emptyMap())).toString()))
            val status = result.optString("status").takeIf { it in listOf("requires_tap", "opening", "ok") } ?: "failed"
            keepRun(request("/runs/$runId/device-result", buildJsonObject { put("path", path); put("status", status); put("detail", result.optString("error").take(300)) }))
        }
    }

    /** Called after each assistant tool call so saved workflows can learn from local actions. */
    fun report(name: String, args: JSONObject, result: JSONObject) {
        val event = WorkflowModel.traceEvent(name, Json.parseToJsonElement(args.toString()).jsonObject, Json.parseToJsonElement(result.toString()).jsonObject) ?: return
        scope.launch { runCatching { request("/trace", event) } }
    }

    // ----- the assistant's tool -----
    /** A yes saves the draft before the model's next call reaches here. Asking about that draft answers with the fact, not "not available". */
    private fun justSaved(args: JSONObject): JSONObject? = listOf("draftId", "runId").firstNotNullOfOrNull { saved[args.optString(it)] }?.let { name -> JSONObject(WorkflowModel.savedResult(name)) }
    suspend fun tool(args: JSONObject): JSONObject = justSaved(args) ?: try {
        val parsed = Json.parseToJsonElement(args.toString()).jsonObject
        val draftId = WorkflowModel.text(parsed, "draftId")
        val revision = draftId?.let { id -> (drafts[id] ?: runCatching { request("/drafts/$id") }.getOrNull())?.let { (it["revision"] as? JsonPrimitive)?.intOrNull } }
        val call = WorkflowModel.request(parsed, UUID.randomUUID().toString(), ZoneId.systemDefault().id, revision)
        val value = try { request(call.path, call.body) } catch (failure: Failure) {
            val current = failure.detail?.get("current") as? JsonObject
            if (WorkflowModel.text(failure.detail, "code") == "revision_conflict" && current != null) { keepDraft(current); throw Failure("The draft changed. Review the latest version.", failure.detail) }
            throw failure
        }
        when (WorkflowModel.text(parsed, "operation")) {
            "list" -> { workflows = (value["workflows"] as? JsonArray)?.map { it.jsonObject } ?: emptyList(); JSONObject(value.toString()) }
            "draft_from_session", "update_draft" -> { keepDraft(value); draftResult(value) }
            "run" -> { (value["run"] as? JsonObject)?.let { keepRun(it) }; JSONObject(value.toString()) }
            "describe" -> JSONObject().put("status", "ok").put("workflow", JSONObject(value.toString()))
            else -> { keepRun(value); JSONObject().put("status", "ok").put("run", JSONObject(value.toString())) }
        }
    } catch (cancelled: CancellationException) { throw cancelled }
    catch (cause: Exception) {
        JSONObject().put("status", "error").put("error", Plain.of(cause, "The workflow request failed.")).also { result ->
            (cause as? Failure)?.detail?.let { detail -> WorkflowModel.text(detail, "code")?.let { result.put("code", it) }; detail["candidates"]?.let { result.put("candidates", org.json.JSONArray(it.toString())) } }
        }
    }

    /** The draft joins the approval group when it has no problems; the model hears the question to ask. */
    private fun draftResult(value: JsonObject): JSONObject {
        val result = JSONObject().put("status", "draft").put("draft", JSONObject(WorkflowModel.modelView(value).toString()))
        val review = ConfirmationReviews.workflowDraft(value)
        if (review != null) { group?.add(review.member); group?.outcomes?.track("workflow", review.member.id); review.fields.forEach { (key, field) -> result.put(key, (field as JsonPrimitive).content) } }
        else result.put("message", "Ask the user to fix the listed problems on the draft card. It is not saved yet.")
        return result
    }
    // ----- card controls -----
    private fun perform(operation: suspend () -> Unit) {
        if (busy) return
        busy = true; error = ""; val stamp = generation
        scope.launch {
            try { current(stamp); operation() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (cause: Exception) { if (stamp == generation) error = Plain.of(cause, "The workflow request failed. Check the card before retrying.") }
            finally { if (stamp == generation) busy = false }
        }
    }
    fun show() = perform {
        workflows = (request("")["workflows"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
        documents = (request("/documents")["documents"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
        cards.recordWorkflow("list", "all", "Saved workflows", "ready")
    }
    fun editDraft(id: String, changes: JsonArray) = perform {
        val revision = (drafts[id]?.get("revision") as? JsonPrimitive)?.intOrNull ?: 1
        keepDraft(request("/drafts/$id/edit", buildJsonObject { put("expectedRevision", revision); put("changes", changes) }))
    }
    /** Save binds to the digest of the version this card shows. */
    fun saveDraft(id: String) = perform { storeDraft(id, "card") }
    private suspend fun storeDraft(id: String, via: String) {
        val shown = drafts[id] ?: error("Open the draft card first.")
        check((shown["errors"] as? JsonArray).isNullOrEmpty()) { "Fix the listed problems before saving." }
        try { request("/drafts/$id/save", buildJsonObject { put("digest", WorkflowModel.text(shown, "digest") ?: ""); put("via", via) }) }
        catch (failure: Exception) { keepDraft(request("/drafts/$id")); throw failure }
        val name = WorkflowModel.text(shown["definition"] as? JsonObject, "name") ?: ""
        drafts = drafts - id; saved = saved + (id to name); cards.recordWorkflow("draft", id, "Workflow saved", "saved"); group?.settle("workflow", id, "done")
        group?.outcomes?.update("workflow", id, "succeeded", WorkflowModel.savedSummary(name))
        workflows = (request("")["workflows"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
    }
    fun discardDraft(id: String) = perform { dropDraft(id) }
    private suspend fun dropDraft(id: String) {
        val name = WorkflowModel.text(drafts[id]?.get("definition") as? JsonObject, "name") ?: ""
        request("/drafts/$id/discard", JsonObject(emptyMap())); drafts = drafts - id; cards.dismiss("workflow-draft:$id")
        group?.settle("workflow", id, "rejected"); group?.outcomes?.update("workflow", id, "rejected", "Save the workflow “$name”.")
    }
    fun run(workflowId: String) = perform {
        val value = request("/runs/start", buildJsonObject { put("workflow", workflowId); put("params", JsonObject(emptyMap())); put("timezone", ZoneId.systemDefault().id); put("operationId", UUID.randomUUID().toString()) })
        (value["run"] as? JsonObject)?.let { keepRun(it) }
    }
    private fun runAction(id: String, path: String, body: JsonObject = JsonObject(emptyMap())) = perform { keepRun(request("/runs/$id/$path", body)) }
    fun values(id: String, values: Map<String, String>) = runAction(id, "values", buildJsonObject { put("values", JsonObject(values.mapValues { JsonPrimitive(it.value) })) })
    fun choose(id: String, path: String, indices: List<Int>) = runAction(id, "choose", buildJsonObject { put("path", path); put("indices", JsonArray(indices.map(::JsonPrimitive))) })
    fun resume(id: String) = runAction(id, "continue")
    fun skipItem(id: String) = runAction(id, "skip-item")
    fun cancel(id: String) = runAction(id, "cancel")
    /** Approves exactly what the card shows: the batch digest, or each action's own digest. */
    fun approve(id: String) = perform {
        val (batch, actions) = reviews[id] ?: error("Load the review first.")
        if (batch != null) request("/batches/${WorkflowModel.text(batch, "id")}/approve", buildJsonObject { put("digest", WorkflowModel.text(batch, "digest")); put("via", "card") }, "/browser")
        else actions.forEach { request("/actions/${WorkflowModel.text(it, "id")}/approve", buildJsonObject { put("digest", WorkflowModel.text(it, "digest")); put("via", "card") }, "/browser") }
        reviews = reviews - id; keepRun(request("/runs/$id"))
    }
    fun reject(id: String) = perform {
        val (batch, actions) = reviews[id] ?: (null to emptyList())
        if (batch != null) request("/batches/${WorkflowModel.text(batch, "id")}/reject", buildJsonObject { put("via", "card") }, "/browser")
        else actions.forEach { request("/actions/${WorkflowModel.text(it, "id")}/reject", buildJsonObject { put("via", "card") }, "/browser") }
        reviews = reviews - id; keepRun(request("/runs/$id"))
    }
}
