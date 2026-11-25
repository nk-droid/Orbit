package com.orbit.app

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import androidx.core.content.ContextCompat
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.google.firebase.auth.FirebaseAuth
import java.net.HttpURLConnection
import java.net.URI
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlinx.coroutines.*
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

data class OrbitReminder(
    val id: String, val title: String, val dueAt: String, val timezone: String,
    val status: String, val revision: Int, val dueVersion: Int, val createdAt: String, val updatedAt: String,
) {
    val instant: Instant get() = OffsetDateTime.parse(dueAt).toInstant()
    fun localLabel(zone: String = ZoneId.systemDefault().id): String = DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withZone(ZoneId.of(zone)).format(instant) + " · " + zone
    val dueLabel: String get() = localLabel()
    fun json() = JSONObject().put("id", id).put("title", title).put("dueAt", dueAt).put("timezone", timezone)
        .put("status", status).put("revision", revision).put("dueVersion", dueVersion).put("createdAt", createdAt).put("updatedAt", updatedAt)
    companion object {
        fun from(value: JSONObject) = OrbitReminder(value.getString("id"), value.getString("title"), DeviceTime.canonical(value.getString("dueAt")), value.getString("timezone"), value.getString("status"), value.getInt("revision"), value.getInt("dueVersion"), DeviceTime.canonical(value.getString("createdAt")), DeviceTime.canonical(value.getString("updatedAt")))
    }
    fun toolJSON() = json().put("localDueAt", DeviceTime.local(instant)).put("displayTimezone", ZoneId.systemDefault().id).put("dueLabel", dueLabel)
}

class RemindersViewModel(application: Application) : AndroidViewModel(application) {
    private val auth = FirebaseAuth.getInstance()
    private val preferences = application.getSharedPreferences("orbit-reminders", 0)
    private var owner: String? = null
    private var generation = 0
    private var syncAgain = false
    private var activation: Job? = null
    private var poll: Job? = null
    private val writeLock = Mutex()
    var items by mutableStateOf<List<OrbitReminder>>(emptyList()); private set
    var queue by mutableStateOf<List<JSONObject>>(emptyList()); private set
    var syncing by mutableStateOf(false); private set
    var online by mutableStateOf(false); private set
    var message by mutableStateOf(""); private set
    var error by mutableStateOf<String?>(null); private set
    var alertStatus by mutableStateOf(""); private set
    private var displayClock by mutableStateOf(DeviceTime.clock())
    val deviceTimezone get() = displayClock.getValue("timezone")
    private val listener = FirebaseAuth.IdTokenListener { activate() }
    private val clockReceiver = object : BroadcastReceiver() { override fun onReceive(context: Context, intent: Intent) { refreshAlerts() } }
    init {
        auth.addIdTokenListener(listener)
        ContextCompat.registerReceiver(application, clockReceiver, IntentFilter().apply { addAction(Intent.ACTION_TIMEZONE_CHANGED); addAction(Intent.ACTION_TIME_CHANGED) }, ContextCompat.RECEIVER_NOT_EXPORTED)
    }

    private fun activate() {
        val next = auth.currentUser?.takeIf { it.isEmailVerified }?.uid
        if (next == owner && (next != null || preferences.getString("owner", null) == null)) return
        val current = ++generation
        syncAgain = false
        activation?.cancel()
        poll?.cancel(); poll = null
        val old = owner ?: preferences.getString("owner", null)
        owner = null; items = emptyList(); queue = emptyList(); syncing = false; online = false; message = ""; error = null
        activation = viewModelScope.launch {
          writeLock.withLock {
            withContext(Dispatchers.IO) {
                if (current != generation) return@withContext
                if (old != null && old != next) ReminderNotifications.clear(getApplication(), old)
                preferences.edit().apply { if (next == null) remove("owner") else putString("owner", next) }.commit()
            }
            if (current != generation) return@launch
            owner = next
            if (next == null) return@launch
            val cached = withContext(Dispatchers.IO) { preferences.getString("cache:$next", null) }
            if (current != generation) return@launch
            try {
                cached?.let {
                    val value = JSONObject(it)
                    items = value.getJSONArray("items").objects().map(OrbitReminder::from)
                    queue = value.getJSONArray("queue").objects()
                }
            } catch (_: Exception) { error = "Could not read the local reminder cache." }
            refreshAlerts()
            poll = viewModelScope.launch { while (isActive) { sync(); delay(20_000) } }
          }
        }
    }

    private suspend fun save(rows: List<OrbitReminder>, changes: List<JSONObject>) {
        val uid = owner ?: throw IllegalStateException("Sign in again to save reminders.")
        val data = JSONObject().put("items", JSONArray(rows.map { it.json() })).put("queue", JSONArray(changes)).toString()
        val saved = withContext(Dispatchers.IO) {
            if (preferences.getString("owner", null) != uid) false
            else preferences.edit().putString("cache:$uid", data).commit()
        }
        check(saved && owner == uid) { "Device storage is unavailable or the account changed. The change was not saved." }
        items = rows; queue = changes
        withContext(Dispatchers.IO) { ReminderNotifications.schedule(getApplication()) }
        refreshAlertLabel()
    }

    private suspend fun request(path: String, operation: JSONObject? = null, retry: Boolean = true): Pair<Int, JSONObject> {
        val uid = owner ?: throw IllegalStateException("Sign in again.")
        val user = auth.currentUser?.takeIf { it.uid == uid } ?: throw IllegalStateException("The account changed.")
        val token = user.getIdToken(!retry).await().token ?: throw IllegalStateException("Sign in again.")
        val result = withContext(Dispatchers.IO) {
            val connection = URI(BuildConfig.API_BASE_URL + "/reminders" + path).toURL().openConnection() as HttpURLConnection
            try {
                connection.connectTimeout = 10_000; connection.readTimeout = 10_000
                connection.requestMethod = if (operation == null) "GET" else "POST"
                connection.setRequestProperty("Authorization", "Bearer $token")
                connection.setRequestProperty("Content-Type", "application/json")
                if (operation != null) { connection.doOutput = true; connection.outputStream.use { it.write(operation.toString().toByteArray()) } }
                val code = connection.responseCode
                val text = (if (code in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader()?.use { it.readText() } ?: "{}"
                code to JSONObject(text)
            } finally { connection.disconnect() }
        }
        check(owner == uid && auth.currentUser?.uid == uid) { "The account changed." }
        return if (result.first == 401 && retry) request(path, operation, false) else result
    }

    suspend fun enqueue(action: String, id: String? = null, revision: Int? = null, title: String? = null, due: Instant? = null, timezone: String? = null): JSONObject = writeLock.withLock {
        val due = due?.truncatedTo(ChronoUnit.MILLIS)
        check(auth.currentUser?.uid == owner && owner != null) { "Sign in again to save reminders." }
        val old = items.find { it.id == id }
        check(action == "create" || (old != null && old.revision == revision)) { "This reminder changed. Review its latest version before editing." }
        check(old == null || queue.none { it.optString("id") == old.id && it.has("error") }) { "Resolve this reminder’s sync conflict first." }
        val title = title?.let { TextRules.trim(it) }
        check(title == null || title.isNotEmpty() && TextRules.length(title) <= 200) { "Use a title between 1 and 200 characters." }
        if (timezone != null) ZoneId.of(timezone)
        check(action != "create" || (title != null && due != null && timezone != null)) { "Choose a title, due date/time, and timezone." }
        check(action != "snooze" || due != null) { "Choose a new due time." }
        val identifier = old?.id ?: UUID.randomUUID().toString()
        val operation = JSONObject().put("operationId", UUID.randomUUID().toString()).put("id", identifier).put("action", action).put("expectedRevision", old?.revision ?: 0)
        if (title != null) operation.put("title", title)
        if (due != null) operation.put("dueAt", DeviceTime.canonical(due))
        if (timezone != null) operation.put("timezone", timezone)
        val now = DeviceTime.canonical(Instant.now())
        val status = mapOf("complete" to "completed", "cancel" to "cancelled", "reopen" to "pending")[action] ?: old?.status ?: "pending"
        val rearm = old != null && ((due != null && due != old.instant) || (status == "pending" && old.status != "pending"))
        val item = OrbitReminder(identifier, title ?: old!!.title, due?.let(DeviceTime::canonical) ?: old!!.dueAt, timezone ?: old!!.timezone,
            status, (old?.revision ?: 0) + 1, (old?.dueVersion ?: 1) + (if (rearm) 1 else 0), old?.createdAt ?: now, now)
        save(items.filter { it.id != identifier } + item, queue + operation)
        message = "Saved on this device: ${item.title} — ${item.dueLabel}. Sync pending."
        viewModelScope.launch { sync() }
        operation
    }

    fun perform(action: suspend () -> Unit) {
        viewModelScope.launch {
            try { action(); error = null }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (cause: Exception) { error = Plain.of(cause, "Could not change the reminder.") }
        }
    }
    fun syncNow() { viewModelScope.launch { sync() } }
    private suspend fun sync() {
        if (owner == null) return
        if (syncing) { syncAgain = true; return }
        syncAgain = false
        val current = generation; syncing = true
        try {
            for (operation in queue) {
                if (operation.has("error") || queue.any { it.optString("id") == operation.getString("id") && it.has("error") }) continue
                val body = JSONObject(operation.toString()).apply { remove("error"); remove("current") }
                val (code, data) = request("/operations", body)
                if (current != generation) return
                writeLock.withLock {
                    if (current != generation) return
                    if (code == 200) {
                        val result = OrbitReminder.from(data.getJSONObject("reminder"))
                        val remaining = queue.filter { it.getString("operationId") != operation.getString("operationId") }
                        val optimistic = items.find { it.id == result.id }
                        val row = if (remaining.any { it.getString("id") == result.id }) optimistic ?: result else result
                        save(items.filter { it.id != result.id } + row, remaining)
                        message = "Synced: ${result.title} — ${result.dueLabel}"
                    } else if (code in listOf(400, 404, 409, 422)) {
                        val detail = data.optJSONObject("detail")
                        val failed = JSONObject(operation.toString()).put("error", detail?.optString("message") ?: data.optString("detail", "The reminder change was rejected. Review its title and due time."))
                        detail?.optJSONObject("current")?.let { failed.put("current", it) }
                        save(items, queue.map { if (it.getString("operationId") == operation.getString("operationId")) failed else it })
                    } else throw IllegalStateException("The sync server is unavailable.")
                }
            }
            val remote = mutableListOf<OrbitReminder>(); var cursor: String? = null
            do {
                val (code, data) = request(if (cursor == null) "" else "?after=$cursor")
                check(code == 200) { "Could not sync reminders." }
                if (current != generation) return
                remote += data.getJSONArray("items").objects().map(OrbitReminder::from)
                cursor = data.optString("nextCursor").takeIf { it.isNotBlank() && it != "null" }
            } while (cursor != null)
            writeLock.withLock {
                if (current != generation) return
                val pending = queue.map { it.getString("id") }.toSet()
                save(remote.filter { it.id !in pending } + items.filter { it.id in pending }, queue)
                online = true
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { if (current == generation) online = false }
        finally { if (current == generation) { syncing = false; if (syncAgain) viewModelScope.launch { sync() } } }
    }
    suspend fun discard(id: String) = writeLock.withLock {
        val current = queue.firstOrNull { it.optString("id") == id && it.has("current") }?.optJSONObject("current")?.let(OrbitReminder::from)
        save(items.filter { it.id != id } + listOfNotNull(current), queue.filter { it.optString("id") != id })
        viewModelScope.launch { sync() }
    }
    fun refreshAlerts() {
        displayClock = DeviceTime.clock()
        refreshAlertLabel()
        viewModelScope.launch(Dispatchers.IO) { ReminderNotifications.schedule(getApplication()) }
    }
    private fun refreshAlertLabel() { alertStatus = ReminderNotifications.status(getApplication()) }
    suspend fun tool(args: JSONObject): JSONObject {
        return try {
            val action = args.opt("action") as? String ?: throw IllegalArgumentException("Choose a reminder action.")
            if (action == "clock") {
                val result = JSONObject(DeviceTime.clock())
                schedule(args)?.let { due -> result.put("resolvedTime", JSONObject().put("dueAt", DeviceTime.canonical(due)).put("localDueAt", DeviceTime.local(due)).put("timezone", ZoneId.systemDefault().id)) }
                return result
            }
            if (action == "list") {
                sync()
                val active = items.filter { args.optBoolean("includeHistory", false) || it.status == "pending" }.sortedBy { it.instant }
                require(!args.has("offset") || isWhole(args.get("offset"))) { "Use a whole number of reminders to skip." }
                val offset = args.optInt("offset", 0)
                check(offset >= 0 && offset <= Int.MAX_VALUE - 50) { "Use a nonnegative integer offset." }
                val complete = online && !syncing && queue.isEmpty()
                JSONObject(DeviceTime.clock()).put("items", JSONArray(active.drop(offset).take(50).map { it.toolJSON() })).put("hasMore", active.size > offset + 50).put("nextOffset", if (active.size > offset + 50) offset + 50 else JSONObject.NULL).put("complete", complete)
                    .put("source", if (complete) "synced" else "device cache")
            } else {
                check(action in listOf("create", "edit", "complete", "cancel", "snooze", "reopen")) { "Unknown reminder action." }
                val due = schedule(args)
                // A new or moved due time must be in the future (60 s of slack for a request that was already on its way).
                if (due != null && action in listOf("create", "edit", "snooze")) DeviceTime.checkDue(due)
                require(!args.has("title") || args.get("title") is String) { "Give the reminder title as text." }
                require(!args.has("revision") || isWhole(args.get("revision"))) { "Give the reminder's revision as a whole number." }
                val operation = enqueue(action, args.optString("id").takeIf { it.isNotBlank() }, if (args.has("revision")) args.getInt("revision") else null,
                    args.optString("title").takeIf { args.has("title") }, due,
                    if (due != null) ZoneId.systemDefault().id else null)
                repeat(100) { if (syncing) delay(100) }
                val pending = queue.find { it.getString("operationId") == operation.getString("operationId") }
                JSONObject().put("status", if (pending?.has("error") == true) "conflict" else if (pending != null) "queued" else "synced")
                    .put("reminder", items.first { it.id == operation.getString("id") }.toolJSON()).put("deviceTime", JSONObject(DeviceTime.clock())).put("alerts", alertStatus).put("error", pending?.optString("error") ?: "")
            }
        } catch (cause: Exception) { JSONObject().put("status", "error").put("error", Plain.of(cause, "The reminder action failed. Check the details and try again.")).put("deviceTime", JSONObject(DeviceTime.clock())) }
    }
    private fun isWhole(value: Any?) = value is Number && value.toDouble().let { it.isFinite() && it % 1.0 == 0.0 && Math.abs(it) < 2e9 }
    private fun schedule(args: JSONObject): Instant? {
        require(!args.has("dueAt") && !args.has("timezone")) { "Give a local date and time, or a number of minutes. Orbit uses this device's time zone, so don't give a time zone or UTC time." }
        for (key in listOf("dueLocal", "utcOffset")) require(!args.has(key) || args.get(key) is String) { "Give the date, time and offset as text." }
        require(!args.has("delayMinutes") || args.get("delayMinutes") is Number) { "Use a positive number of minutes." }
        return DeviceTime.schedule(args.optString("dueLocal").takeIf { args.has("dueLocal") }, if (args.has("delayMinutes")) args.getDouble("delayMinutes") else null, args.optString("utcOffset").takeIf { args.has("utcOffset") })
    }
    override fun onCleared() { poll?.cancel(); auth.removeIdTokenListener(listener); getApplication<Application>().unregisterReceiver(clockReceiver); super.onCleared() }
}

fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }
