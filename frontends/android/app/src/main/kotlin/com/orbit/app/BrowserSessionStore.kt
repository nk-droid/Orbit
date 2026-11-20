package com.orbit.app

import androidx.compose.runtime.*
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.*
import kotlinx.coroutines.tasks.await
import kotlinx.serialization.json.*
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.util.UUID

/** Client for /api/browser. Model calls prepare and read; approvals exist only on the card. */
class BrowserSessionStore(private val owner: String, private val cards: TaskCardStore) {
    var state by mutableStateOf<JsonObject>(buildJsonObject { put("status", "none") }); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf(""); private set
    val session get() = BrowserSessionModel.session(state)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var generation = 0
    private var watcher: Job? = null
    private var refreshing = false

    private fun current(stamp: Int = generation) { check(stamp == generation && FirebaseAuth.getInstance().currentUser?.let { it.uid == owner && it.isEmailVerified } == true) { "The Orbit account changed. Start the browser again after signing in." } }
    private suspend fun request(path: String, body: JsonObject? = null, retry: Boolean = true): JsonObject {
        val stamp = generation; current(stamp)
        val token = FirebaseAuth.getInstance().currentUser!!.getIdToken(!retry).await().token ?: error("Sign in again.")
        current(stamp)
        val (code, text) = withContext(Dispatchers.IO) {
            val connection = URI(BuildConfig.API_BASE_URL + "/browser" + path).toURL().openConnection() as HttpURLConnection
            try {
                connection.instanceFollowRedirects = false; connection.connectTimeout = 25_000; connection.readTimeout = 60_000
                connection.requestMethod = if (body == null) "GET" else "POST"
                connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Cache-Control", "no-store")
                if (body != null) { connection.doOutput = true; connection.setRequestProperty("Content-Type", "application/json"); connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) } }
                val code = connection.responseCode
                val text = (if (code in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader(Charsets.UTF_8)?.use { reader ->
                    val result = StringBuilder(); val buffer = CharArray(8192)
                    while (true) { val count = reader.read(buffer); if (count < 0) break; check(result.length + count <= 1_200_000) { "Browser response is too large." }; result.append(buffer, 0, count) }; result.toString()
                } ?: "{}"
                code to text
            } finally { connection.disconnect() }
        }
        current(stamp)
        val value = Json.parseToJsonElement(text).jsonObject
        if (code == 401 && retry) return request(path, body, false)
        check(code in 200..299) { ((value["detail"] as? JsonObject)?.let { BrowserSessionModel.text(it, "message") }) ?: (value["detail"] as? JsonPrimitive)?.contentOrNull ?: "The Orbit browser request failed. Check the card before retrying." }
        return value
    }

    /** Polls only while a session is open: fast while busy or awaiting approval, slower otherwise. */
    fun start() {
        watcher?.cancel()
        watcher = scope.launch {
            var tick = 0
            while (isActive) {
                delay(2000); tick++
                val open = session?.let { BrowserSessionModel.text(it, "status") in BrowserSessionModel.activeStatuses } == true
                if (open && (BrowserSessionModel.needsFastPolling(state) || tick % 5 == 0)) refresh()
            }
        }
    }
    fun pause() { watcher?.cancel(); watcher = null }
    fun close() { generation++; pause(); scope.cancel(); state = buildJsonObject { put("status", "none") } }

    suspend fun refresh(show: Boolean = false) {
        if (refreshing) return
        refreshing = true; val stamp = generation
        try {
            val value = request("/sessions/current"); current(stamp); state = value; error = ""
            cards.recordBrowserSession(session?.let { BrowserSessionModel.text(it, "title") } ?: "", if (BrowserSessionModel.pending(value).isNotEmpty()) "pending" else session?.let { BrowserSessionModel.text(it, "status") } ?: "closed", show)
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (cause: Exception) { if (show && stamp == generation) error = cause.message ?: "Could not load the Orbit browser." }
        finally { refreshing = false }
    }
    fun show() { scope.launch { refresh(true) } }

    suspend fun tool(args: JSONObject): JSONObject = try {
        val body = BrowserSessionModel.requestBody(Json.parseToJsonElement(args.toString()).jsonObject, UUID.randomUUID().toString())
        val value = request("/tool", body)
        refresh(true)
        JSONObject(value.toString())
    } catch (cancelled: CancellationException) { throw cancelled }
    catch (cause: Exception) { JSONObject().put("status", "error").put("error", cause.message ?: "The browser request failed.") }

    private fun perform(operation: suspend () -> Unit) {
        if (busy) return
        busy = true; error = ""; val stamp = generation
        scope.launch {
            try { current(stamp); operation(); refresh(true) }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (cause: Exception) { if (stamp == generation) error = cause.message ?: "The browser request failed. Check the card before retrying." }
            finally { if (stamp == generation) busy = false }
        }
    }
    fun approve(action: JsonObject) = perform { request("/actions/${BrowserSessionModel.text(action, "id")}/approve", buildJsonObject { put("digest", BrowserSessionModel.text(action, "digest")) }) }
    /** Card only: let the assistant see screenshots of this browser session, or stop. */
    fun allowScreenshots(allow: Boolean) = session?.let { s -> perform { request("/sessions/${BrowserSessionModel.text(s, "id")}/screenshots", buildJsonObject { put("allow", allow) }) } }
    fun reject(action: JsonObject) = perform { request("/actions/${BrowserSessionModel.text(action, "id")}/reject", JsonObject(emptyMap())) }
    fun grant(origin: String) = session?.let { s -> perform { request("/sessions/${BrowserSessionModel.text(s, "id")}/grants", buildJsonObject { put("origin", origin) }) } }
    fun stop() = session?.let { s -> perform { request("/sessions/${BrowserSessionModel.text(s, "id")}/close", JsonObject(emptyMap())) } }
    /** Best effort on sign-out; the server's idle timeout covers failures. */
    suspend fun closeForSignOut() { runCatching { session?.let { s -> request("/sessions/${BrowserSessionModel.text(s, "id")}/close", JsonObject(emptyMap())) } } }
}
