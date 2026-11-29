package com.orbit.app

import android.app.*
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import androidx.compose.runtime.*
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.google.firebase.auth.FirebaseAuth
import java.util.UUID
import kotlinx.coroutines.*
import org.json.JSONObject

/** Process-only consent; no projection token or screen content is persisted. */
class ScreenAwareness(private val application: Application, private val scope: CoroutineScope) {
    var phase by mutableStateOf("idle"); private set
    var pending by mutableStateOf<ScreenConsent?>(null); private set
    var question by mutableStateOf(ScreenPolicy.QUESTION)
    var answer by mutableStateOf(""); private set
    var error by mutableStateOf(""); private set
    var importing by mutableStateOf(false); private set
    var modelProgress by mutableStateOf(0); private set
    var modelSelected by mutableStateOf(false); private set
    var frames by mutableStateOf(0); private set
    var sessionApproved by mutableStateOf(false); private set
    var sourceReady by mutableStateOf(false); private set
    var sourceRequestId by mutableStateOf(""); private set
    var pauseCloud: () -> Unit = {}
    /** The shared approval group, set by the runtime. A yes opens the consent screen; Android's screen picker still needs a tap. */
    var group: ApprovalGroup? = null
    val groupActions = object : MemberActions {
        override suspend fun approve(member: GroupMember, via: String) {
            val consent = pending
            check(consent != null && consent.id == member.id && consent.valid(consent.id, owner, SystemClock.elapsedRealtime())) { "This screen access request expired. Ask again." }
            check(modelSelected && !importing) { "Install the local model first, then allow screen access." }
            application.startActivity(Intent(application, ScreenCaptureConsentActivity::class.java).putExtra("request_id", consent.id).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        override suspend fun reject(member: GroupMember, via: String) { if (pending?.id == member.id) finish() }
    }
    private val prefs = application.getSharedPreferences("orbit-screen", Context.MODE_PRIVATE)
    /** Read answers aloud with a voice installed on this phone. Remembered on this device. */
    var readAloud by mutableStateOf(prefs.getBoolean("readAloud", true)); private set
    var speechNote by mutableStateOf(""); private set
    private val speaker by lazy { LocalSpeaker(application) { message -> speechNote = message } }
    fun chooseReadAloud(value: Boolean) { readAloud = value; prefs.edit().putBoolean("readAloud", value).apply(); if (!value) speaker.stop() }
    private var approvedOwner: String? = null
    private var requestedMode = "snapshot"
    @Volatile private var analysis: ScreenAnalysis? = null
    val privateMode get() = phase != "idle"
    @Volatile var grant: ScreenGrant? = null; private set
    var model = LocalScreenModel(application); private set
    /** Gemini Nano through Firebase AI Logic when this phone supports it; otherwise LiteRT-LM with FastVLM. Both on the device. */
    private val nano = NanoVision()
    var engine by mutableStateOf("fastvlm"); private set
    private fun pickEngine() { engine = if (GeminiNano.ready) "nano" else "fastvlm"; modelSelected = GeminiNano.ready || model.installed }
    fun downloadNano() { scope.launch { GeminiNano.download(); pickEngine() } }
    private var setup: Job? = null
    private var work: Job? = null
    private var expiry: Job? = null
    val owner get() = FirebaseAuth.getInstance().currentUser?.takeIf { it.isEmailVerified }?.uid
    init { modelSelected = model.installed; scope.launch { GeminiNano.refresh(); pickEngine() } }
    fun request(args: JSONObject): JSONObject = try {
        val (action, prompt) = ScreenPolicy.request(args.keys().asSequence().associateWith { args.get(it) })
        when (action) {
            "status" -> JSONObject().put("status", phase).put("localOnly", true).put("approvedForSession", sessionApproved && approvedOwner == owner).put("sourceReady", sourceReady).put("requiresConfirmation", pending != null)
            "stop" -> { stop(); JSONObject().put("status", "stopped").put("localOnly", true) }
            else -> {
                val uid = owner ?: error("Sign in to Orbit first.")
                if (phase in listOf("preparing", "choosing", "analyzing") || importing) JSONObject().put("status", "busy").put("localOnly", true)
                else {
                    if (approvedOwner != null && approvedOwner != uid) stop()
                    finish(); question = prompt; requestedMode = action; pickEngine()
                    sourceRequestId = UUID.randomUUID().toString()
                    if (sessionApproved && approvedOwner == uid) {
                        if (sourceReady && grant?.valid(uid) == true) startAnalysis(action) else phase = "reconnect"
                        JSONObject().put("status", if (sourceReady) "local_processing" else "source_selection_required").put("localOnly", true).put("approvedForSession", true)
                    } else {
                        val request = ScreenConsent(sourceRequestId, uid, action, SystemClock.elapsedRealtime() + 60_000)
                        pending = request; phase = "confirmation"
                        expiry = scope.launch { delay(60_000); if (pending?.id == request.id) error = "This first confirmation expired. Request a fresh confirmation; no screen was captured." }
                        showRequestNotification()
                        val review = ConfirmationReviews.screen(request.id, System.currentTimeMillis() / 1000.0 + 60)
                        group?.add(review.member)
                        JSONObject().put("status", "confirmation_required").put("requestId", request.id).put("localOnly", true).also { out -> review.fields.forEach { (key, field) -> out.put(key, (field as kotlinx.serialization.json.JsonPrimitive).content) } }
                    }
                }
            }
        }
    } catch (cause: Exception) { JSONObject().put("status", "error").put("error", Plain.of(cause, "Invalid screen request.")) }
    fun importModel(uri: Uri) = installModel(uri)
    fun downloadModel() = installModel(null)
    private fun installModel(uri: Uri?) {
        if (importing || grant != null) return
        importing = true; modelProgress = 0; error = ""
        val local = model
        setup = scope.launch {
            try {
                val progress: (Int) -> Unit = { value -> scope.launch { modelProgress = value } }
                if (uri != null) local.importModel(uri, progress) else local.download(progress)
                pickEngine()
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (cause: Exception) { error = cause.message?.takeIf { it.startsWith("Free enough") } ?: "Could not install/verify the local model. Check free storage, file access, or download connection. No screen was captured." }
            finally { importing = false }
        }
    }
    /** Only the user button in the panel starts this nonexported consent activity. */
    fun confirm(id: String): ScreenGrant? {
        val uid = owner ?: return null
        val consent = pending
        val remembered = sessionApproved && approvedOwner == uid && phase in listOf("reconnect", "error") && id == sourceRequestId
        if (!remembered && (consent == null || !consent.valid(id, uid, SystemClock.elapsedRealtime()))) { error = "This first confirmation expired or changed. Request screen access again."; return null }
        if (!modelSelected || TextRules.isBlank(question) || TextRules.length(question) > 1000) { error = "Install the local model and enter a screen question first."; return null }
        expiry?.cancel(); expiry = null
        consent?.let { group?.settle("screen", it.id, "done") }
        approvedOwner = uid; sessionApproved = true
        val active = ScreenGrant(UUID.randomUUID().toString(), uid)
        grant = active; pending = null; phase = "preparing"; error = ""
        cancelRequestNotification()
        return active
    }
    suspend fun prepare(active: ScreenGrant) {
        check(active === grant && active.valid(owner))
        prepareEngine()
        check(active === grant && active.valid(owner))
        phase = "choosing"
    }
    fun active(id: String) = grant?.takeIf { it.id == id && it.valid(owner) && sessionApproved && approvedOwner == owner }
    fun sourceStarted(id: String) {
        if (active(id) == null) return
        sourceReady = true
        startAnalysis(requestedMode)
    }
    fun analysisFor(id: String): ScreenAnalysis? = if (sourceReady && active(id) != null) analysis?.takeIf { it.valid(owner) } else null
    fun startAnalysis(mode: String = "snapshot") {
        val source = grant ?: return
        val uid = owner ?: return
        if (mode !in listOf("snapshot", "stream") || !sourceReady || !source.valid(uid) || approvedOwner != uid || !sessionApproved || phase == "analyzing" || TextRules.isBlank(question) || TextRules.length(question) > 1000) return
        cancelAnalysis(); requestedMode = mode
        val request = ScreenAnalysis(UUID.randomUUID().toString(), uid, mode, question.trim())
        phase = "preparing"; error = ""
        pauseCloud()
        work = scope.launch {
            try {
                prepareEngine()
                if (grant !== source || !source.valid(owner) || !isActive) return@launch
                analysis = request; phase = "sharing"
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { fail("The local model could not prepare. No cloud fallback was used.") }
        }
    }
    fun process(request: ScreenAnalysis, bytes: ByteArray, complete: () -> Unit) {
        work = scope.launch {
            try {
                if (request !== analysis || !request.valid(owner) || grant?.valid(owner) != true) return@launch
                phase = "analyzing"
                val result = analyzeLocally(bytes, request.question)
                if (request !== analysis || !request.valid(owner) || grant?.valid(owner) != true) return@launch
                answer = result; frames++
                if (readAloud) speaker.say(result)
                phase = if (request.mode == "snapshot") "result" else "sharing"
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { if (request === analysis) fail("The local model could not analyze this frame. No cloud fallback was used.") }
            finally { bytes.fill(0); complete() }
        }
    }
    private suspend fun prepareEngine() { if (engine == "nano") GeminiNano.warmUp() else model.prepare() }
    /** Gemini Nano first; if it can't answer on this device, FastVLM when installed. Never a cloud model. */
    private suspend fun analyzeLocally(bytes: ByteArray, question: String): String {
        if (engine != "nano") return model.analyze(bytes, question)
        return try { nano.analyze(bytes.copyOf(), question) }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) {
            if (!model.installed) throw failure
            engine = "fastvlm"; model.prepare(); model.analyze(bytes, question)
        }
    }
    private fun cancelAnalysis() { analysis?.revoke(); analysis = null; work?.cancel(); work = null; model.cancel() }
    fun fail(message: String) { finish(); phase = "error"; error = message }
    /** Done pauses pixel processing, clears local text, and retains the selected OS source. */
    fun finish() {
        cancelAnalysis(); pending?.let { group?.settle("screen", it.id, "cancelled") }; pending = null; if (readAloud) speaker.stop()
        setup?.cancel(); setup = null; importing = false; expiry?.cancel(); expiry = null
        if (!sourceReady) { grant?.revoke(); grant = null }
        cancelRequestNotification()
        phase = "idle"; answer = ""; error = ""; question = ScreenPolicy.QUESTION; frames = 0
    }
    /** OS revocation/lock ends the source, but does not forget the app-session approval. */
    fun sourceLost() {
        sourceReady = false; grant?.revoke(); grant = null; finish()
        val previous = model; model = LocalScreenModel(application); scope.launch { previous.close() }
        application.stopService(Intent(application, ScreenCaptureService::class.java))
    }
    /** User Stop, sign-out, task close, or process initialization clears approval. */
    fun stop() { sourceLost(); approvedOwner = null; sessionApproved = false; sourceRequestId = "" }
    private fun cancelRequestNotification() { application.getSystemService(NotificationManager::class.java).cancel(4104) }
    private fun showRequestNotification() {
        runCatching {
            val manager = application.getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(NotificationChannel("orbit-screen-requests", "Orbit screen requests", NotificationManager.IMPORTANCE_DEFAULT))
            if (!NotificationManagerCompat.from(application).areNotificationsEnabled()) return
            val open = PendingIntent.getActivity(application, 4104, Intent(application, MainActivity::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            manager.notify(4104, NotificationCompat.Builder(application, "orbit-screen-requests").setSmallIcon(R.drawable.ic_orbit_notification).setColor(application.getColor(R.color.orbit_accent)).setContentTitle("Screen access needs your approval")
                .setContentText("Open Orbit to review a local screen request.").setContentIntent(open).setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setAutoCancel(true).build())
        }
    }
}
