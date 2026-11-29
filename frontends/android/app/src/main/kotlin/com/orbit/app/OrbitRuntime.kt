package com.orbit.app

import android.Manifest
import android.app.Application
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.SystemClock
import androidx.compose.runtime.*
import androidx.core.content.ContextCompat
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import org.json.JSONObject

/** Process-scoped state, kept alive by a user-started foreground service when listening. */
class OrbitRuntime(private val application: Application) : ViewModelStoreOwner {
    override val viewModelStore = ViewModelStore()
    private val provider = ViewModelProvider(this, ViewModelProvider.AndroidViewModelFactory.getInstance(application))
    val voice = provider[VoiceViewModel::class.java]
    val reminders = provider[RemindersViewModel::class.java]
    val cards = TaskCardStore()
    var workspace by mutableStateOf<WorkspaceStore?>(null); private set
    var notion by mutableStateOf<NotionStore?>(null); private set
    var github by mutableStateOf<GitHubStore?>(null); private set
    /** One approval group across Notion, GitHub and Google (spec: parallel-tools §4.5): reviews prepared in one turn, decided together. */
    var group by mutableStateOf<ApprovalGroup?>(null); private set
    private var groupSubscription: (() -> Unit)? = null
    var browse by mutableStateOf<BrowserSessionStore?>(null); private set
    var workflows by mutableStateOf<WorkflowStore?>(null); private set
    var tasks by mutableStateOf<TaskStore?>(null); private set
    private var devices: DeviceCommandStore? = null
    var memory by mutableStateOf<MemoryStore?>(null); private set
    /** Set by a memory card's Review button; MainActivity opens Settings → Memory with this filter. */
    var settingsRequest by mutableStateOf<String?>(null)
    /** A short status line for an answer that decided nothing ("Which one?", "Type … to confirm", "That review expired"). No model call. */
    var confirmationNotice by mutableStateOf(""); private set
    private var noticeJob: Job? = null
    private fun showConfirmationNotice(text: String?) {
        noticeJob?.cancel(); confirmationNotice = text.orEmpty()
        if (!text.isNullOrEmpty()) noticeJob = scope.launch { delay(8_000); confirmationNotice = "" }
    }
    /** The settings screen's hooks (permission dialogs, panels, sign-out), set by MainActivity while it is shown. */
    @Volatile var settingsUi: SettingsUi? = null
    /** "Use the cloud when this device can't run it" lives here so the settings screen and a voice change show the same value. */
    var hybridCloudFallback by mutableStateOf(HybridTask.cloudFallbackAllowed(application)); private set
    fun changeHybridCloudFallback(allowed: Boolean) { HybridTask.setCloudFallback(application, allowed); hybridCloudFallback = allowed }
    private val settingsHost = RuntimeSettingsHost(this, application)
    /** `orbit_settings` and the settings the user can name by voice (settings.json). A prepared change joins the approval group. */
    val settings = SettingsTool({ settingsHost }, { group }, CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate), notify = { showConfirmationNotice(it) })
    /** Card buttons and settings named in the user's own words. Runs controls on the main thread. */
    private val controlRouter = VoiceControlRouter(execute = { control, value -> control.run(value) })
    /** The user's own words (speech transcript or typed message, never model output): answer a pending control confirmation, decide the group's reviews, run a card command, then a named button or setting. The message still reaches the assistant. */
    private suspend fun heard(text: String, via: String): String? {
        val answered = withContext(Dispatchers.Main.immediate) { controlRouter.answer(text) }
        if (answered?.consumed == true) { showConfirmationNotice(answered.notice); return null }
        val shared = group ?: notion?.group
        val decision = runCatching { shared?.hear(text, via) }.getOrNull()
        val reply = Confirmations.reply(decision, shared?.typedName())
        showConfirmationNotice(reply ?: answered?.notice)
        val command = cardCommand(text)
        if (command != null) { runCardCommand(command, via); return decision }
        // A yes or no that decided a review is spent; everything else may name a button or a setting.
        if (decision == "yes" || decision == "no") return decision
        withContext(Dispatchers.Main.immediate) { controlRouter.match(text) }?.notice?.let { showConfirmationNotice(it) }
        return decision
    }
    /** Undo restores the cards just closed (within their 8 s window); every other command runs only when exactly one visible card offers it. */
    private fun runCardCommand(command: String, via: String) {
        if (command == "undo") { if (cards.notice.undoCount > 0) cards.undo(); return }
        CardCommands.run(command, via)
    }
    /** The Continue / Start fresh buttons on the continue card. */
    fun continueConversation(yes: Boolean) { val store = memory ?: return; scope.launch { runCatching { voice.applyReplay(store.choose(yes)) } } }
    private var deviceWatching: Boolean? = null
    var maps by mutableStateOf<MapsStore?>(null); private set
    val locationHelper = LocationHelper(application)
    /** The current voice session's transcript. In memory only; cleared when the session ends or the account changes. */
    var record by mutableStateOf(SessionRecord()); private set
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val preferences = application.getSharedPreferences("orbit-listening", 0)
    private val wakeResume = WakeResumeStore(application)
    var backgroundEnabled by mutableStateOf(preferences.getBoolean("background", false)); private set
    var wakeArmed by mutableStateOf(false); private set
    var wakeState by mutableStateOf("off"); private set
    var listeningError by mutableStateOf<String?>(null); private set
    var transitioning by mutableStateOf(false); private set
    private val wake = WakeWordEngine(application, scope)
    private val chrome = ChromeActions(application)
    private var operation: Job? = null
    private var owner: String? = null
    private var uiVisible = false
    private var workspaceWatching = false
    private var taskWatching: Boolean? = null
    private var consentCheckAt = 0L
    private var service: BackgroundVoiceService? = null
    private var serviceRequested = false
    private var whenReady: (() -> Unit)? = null
    private var startDeadline: Job? = null
    private var lastNotification = ""
    private var chromeReadyAt: Long? = null
    private var stopping = false
    private val auth = FirebaseAuth.getInstance()
    val screen = ScreenAwareness(application, scope)
    private val setupPreferences = application.getSharedPreferences("orbit-setup", 0)
    val setup = SetupStore(Json.parseToJsonElement(BuildConfig.SETUP_TOOL).jsonObject,
        read = { setupPreferences.getString(it, null) }, write = { key, value -> setupPreferences.edit().putString(key, value).commit() }, readiness = {
            buildJsonObject {
                val configured = workspace?.status?.opt("configured") as? Boolean
                put("googleConfigured", configured?.let { JsonPrimitive(it) } ?: JsonNull)
                put("googleConnections", workspace?.connections?.size ?: 0)
                put("googleServices", JsonArray((workspace?.connections ?: emptyList()).flatMap { row -> row.optJSONArray("services")?.let { list -> (0 until list.length()).map(list::getString) } ?: emptyList() }.distinct().map(::JsonPrimitive)))
                put("notificationsEnabled", ReminderNotifications.enabled(application)); put("voiceEnabled", voice.micOn)
                put("screenReady", screen.modelSelected && screen.sessionApproved)
            }
        })
    private val accountListener = FirebaseAuth.IdTokenListener {
        val next = auth.currentUser?.takeIf { it.isEmailVerified }?.uid
        if (next != owner) {
            // Initial identity attachment has no old session to stop. A real account change does.
            if (owner != null) { screen.stop(); stopAll() }
            voice.reset(); cards.clear(); workspace?.close(); notion?.close(); github?.close(); browse?.close(); workflows?.close(); tasks?.close(); devices?.close(); memory?.close(); maps?.endSession(); locationHelper.forget(); record = record.clear()
            // A different account must never see the previous account's tasks, outbox or device credential.
            if (owner != null && owner != next) TaskStore.wipe(application, owner!!)
            owner = next; workspace = next?.let { WorkspaceStore(it, cards) }; notion = next?.let { NotionStore(it, cards) }; github = next?.let { GitHubStore(it, cards) }; browse = next?.let { BrowserSessionStore(it, cards) }
            workflows = next?.let { WorkflowStore(it, cards) { args -> chrome.request(args, uiVisible) } }
            tasks = next?.let { TaskStore(application, it, cards, reminders) }; taskWatching = null
            devices = tasks?.let { DeviceCommandStore(it, cards) }; deviceWatching = null
            memory = tasks?.let { MemoryStore(it, cards) }; memory?.let { store -> scope.launch { store.load() } }
            maps = next?.let { MapsStore(it, cards, locationHelper) }
            groupSubscription?.invoke(); groupSubscription = null
            group = if (notion != null && github != null && workspace != null && browse != null && workflows != null && tasks != null && memory != null) ApprovalGroup(mapOf(
                "notion" to notion!!.groupActions, "github" to github!!.groupActions, "google" to workspace!!.groupActions, "browser" to browse!!.groupActions,
                "tasks" to tasks!!.groupActions, "workflow" to workflows!!.groupActions, "memory" to memory!!.groupActions, "screen" to screen.groupActions, "settings" to settings.groupActions)).also { shared ->
                notion!!.group = shared; github!!.group = shared; workspace!!.group = shared; browse!!.group = shared; tasks!!.group = shared; workflows!!.group = shared; memory!!.group = shared
                groupSubscription = shared.subscribe { cards.recordGroup(shared.view) }
                shared.outcomes = Outcomes()
            } else null
            screen.group = group; voice.outcomes = group?.outcomes
            setup.activate(next)
            workspaceWatching = false; syncWorkspacePolling()
        }
    }
    val microphoneLabel get() = when {
        voice.active -> voice.microphoneLabel
        wakeState == "loading" -> "Preparing Hey Orbit…"
        wakeState == "armed" -> "Hey Orbit · on device"
        else -> voice.microphoneLabel
    }

    init {
        screen.pauseCloud = { stopAll() }
        voice.setupTool = { args ->
            val result = JSONObject(setup.tool(Json.parseToJsonElement(args.toString()).jsonObject).toString())
            if (result.optString("status") == "connect_requested") workspace?.connectForSetup(setup.progress.services) ?: JSONObject().put("status", "error").put("error", "Google account connections are unavailable.") else result
        }
        voice.setupContext = setup::context
        voice.screenTool = { screen.request(it) }
        voice.chromeTool = { chrome.request(it, uiVisible) }
        voice.browseTool = { args -> browse?.tool(args) ?: JSONObject().put("status", "error").put("error", "Sign in to use the Orbit browser.") }
        voice.settingsTool = { args -> settings.tool(args) }
        VoiceControlRegistry.settings = { settings.controls() }
        voice.workflowTool = { args -> workflows?.tool(args) ?: JSONObject().put("status", "error").put("error", "Sign in to use saved workflows.") }
        voice.notionAvailable = { notion != null }
        voice.notionHear = { text, via -> heard(text, via) }
        voice.approvalGroup = { group }
        voice.notionTool = { args -> notion?.let { JSONObject(it.tool(Json.parseToJsonElement(args.toString()).jsonObject).toString()) } ?: JSONObject().put("status", "error").put("error", "Sign in to use Notion.") }
        voice.githubAvailable = { github != null }
        voice.githubTool = { args -> github?.let { JSONObject(it.tool(Json.parseToJsonElement(args.toString()).jsonObject).toString()) } ?: JSONObject().put("status", "error").put("error", "Sign in to use GitHub.") }
        voice.mapsTool = { args -> maps?.tool(args) ?: JSONObject().put("status", "error").put("error", "Sign in to use Google Maps.") }
        voice.onInputText = { record = record.input(it) }; voice.onOutputText = { record = record.output(it) }; voice.onTurnEnd = { record = record.endTurn(); memory?.record(record.entries) }; voice.onCardShown = { record = record.card(it) }
        // Memory: upload what's left and pause before the transcript is cleared, so another device can continue.
        voice.onSessionEnd = { memory?.end(record.entries); record = record.clear(); maps?.endSession() }
        voice.memoryOn = { memory?.on == true }
        voice.memoryPrepare = { memory?.prepare() ?: MemoryPlan() }
        voice.memoryTool = { args -> memory?.tool(args) ?: JSONObject().put("status", "error").put("error", "Sign in to use memory.") }
        voice.onResumptionHandle = { memory?.rememberHandle(it) }
        voice.onDropHandle = { memory?.dropHandle() }
        voice.onTypedText = { record = record.typed(it) }
        voice.onEndPhrase = { endByPhrase() }
        voice.onReplay = { plan -> record = record.replay(plan.turns.map { turn -> Triple(turn["role"]?.jsonPrimitive?.content ?: "user", turn["text"]?.jsonPrimitive?.content ?: "", (turn["device"] as? kotlinx.serialization.json.JsonObject)?.get("displayName")?.jsonPrimitive?.content) }, plan.from ?: "Continued on this device") }
        voice.deviceTool = { args -> devices?.tool(args) ?: JSONObject().put("status", "error").put("error", "Sign in to use your other devices.") }
        voice.taskTool = { args -> tasks?.tool(args) ?: JSONObject().put("status", "error").put("error", "Sign in to use tasks.") }
        voice.onToolResult = { name, args, result -> workflows?.report(name, args, result) }
        voice.onTurnInterrupted = { chrome.cancelQueued() }
        // Audio-focus loss ends all listening, including wake re-arming after a phone call.
        voice.onAudioFocusLost = { stopAll(); listeningError = "Listening stopped because another app needs audio. Start it again when ready." }
        auth.addIdTokenListener(accountListener)
        scope.launch {
            while (isActive) {
                delay(250)
                if (stopping || transitioning || serviceRequested) continue
                if (screen.privateMode && (voice.phase in listOf("idle", "standby", "listening", "error")) && (voice.active || wakeArmed || service != null)) stopAll()
                if (voice.phase == "error") chrome.cancelQueued()
                if (chrome.hasQueued && voice.phase in listOf("standby", "listening")) {
                    // Require a stable drained state: an IO playback worker may still be accepting its first packet.
                    val now = SystemClock.elapsedRealtime()
                    if (chromeReadyAt == null) chromeReadyAt = now
                    if (now - chromeReadyAt!! >= 350) { chromeReadyAt = null; chrome.finishReply(uiVisible)?.let { listeningError = it } }
                } else chromeReadyAt = null
                if (service != null && SystemClock.elapsedRealtime() >= consentCheckAt) {
                    consentCheckAt = SystemClock.elapsedRealtime() + 2000
                    if (!BackgroundVoiceService.notificationsVisible(application) || ContextCompat.checkSelfPermission(application, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                        stopAll(); listeningError = "Listening stopped because microphone or notification access is off."; continue
                    }
                }
                if (voice.phase == "error" && wakeArmed) {
                    stopAll(); listeningError = voice.error
                } else if (ListeningPolicy.returnToWake(wakeArmed, voice.phase == "listening", SystemClock.elapsedRealtime() - voice.lastInteractionAt)) {
                    voice.stop(); armDetector()
                } else if (wakeArmed && voice.active && !voice.micOn && voice.phase == "standby") {
                    voice.stop(); armDetector()
                } else if (wakeArmed && !voice.active && wakeState == "off") armDetector()
                updateLifetime()
                syncWorkspacePolling()
            }
        }
    }

    private fun syncWorkspacePolling() {
        val visibleTasks = uiVisible || voice.active
        if (taskWatching != visibleTasks) { taskWatching = visibleTasks; tasks?.watch(visibleTasks) }
        if (deviceWatching != visibleTasks) { deviceWatching = visibleTasks; devices?.watch(visibleTasks) }
        val shouldWatch = workspace != null && (uiVisible || voice.active)
        if (shouldWatch == workspaceWatching) return
        workspaceWatching = shouldWatch
        if (shouldWatch) { workspace?.start(); notion?.start(); github?.start(); browse?.start(); workflows?.start() } else { workspace?.pause(); notion?.pause(); github?.pause(); browse?.pause(); workflows?.pause() }
    }
    fun enter() {
        // A cold manual launch never re-arms listening from a stale pre-force-stop ticket.
        if (service == null && !serviceRequested && !wakeArmed) wakeResume.clear()
        uiVisible = true; syncWorkspacePolling()
    }
    fun leave() {
        uiVisible = false
        if (!ListeningPolicy.keepService(backgroundEnabled, wakeArmed, voice.active) || service == null) stopAll()
        syncWorkspacePolling()
    }

    private fun backgroundAllowed(): Boolean {
        listeningError = null
        val message = when {
            owner == null -> "Sign in with a verified Orbit account first."
            ContextCompat.checkSelfPermission(application, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED -> "Allow microphone access to listen in the background."
            !BackgroundVoiceService.notificationsVisible(application) -> "Enable Orbit notifications so you can see and stop background listening."
            else -> null
        }
        listeningError = message
        return message == null
    }
    private fun withService(action: () -> Unit) {
        if (service != null) { action(); return }
        if (!uiVisible || !backgroundAllowed()) { if (!uiVisible) listeningError = "Open Orbit to start background listening."; transitioning = false; return }
        whenReady = action
        if (serviceRequested) return
        serviceRequested = true
        try {
            ContextCompat.startForegroundService(application, Intent(application, BackgroundVoiceService::class.java))
            startDeadline = scope.launch { delay(8000); if (serviceRequested) serviceFailed("Android could not start background listening. Open Orbit and try again.") }
        } catch (_: Exception) { serviceFailed("Android could not start background listening. Open Orbit and try again.") }
    }
    fun serviceReady(value: BackgroundVoiceService, recoverWake: Boolean = false) {
        service = value; serviceRequested = false; startDeadline?.cancel(); startDeadline = null
        val next = whenReady; whenReady = null
        if (recoverWake) {
            val currentOwner = auth.currentUser?.takeIf { it.isEmailVerified }?.uid
            if (!wakeResume.mayResume(currentOwner, systemRestart = true)) { stopAll(); return }
            backgroundEnabled = true; wakeArmed = true; voice.clearFailure(); armDetector()
        } else next?.invoke()
        syncWorkspacePolling(); updateNotification()
    }
    fun serviceFailed(message: String) { stopAll(); listeningError = message }
    fun serviceDestroyed(value: BackgroundVoiceService) {
        if (service !== value) return
        service = null; stopAll()
    }

    fun configureBackground(enabled: Boolean) {
        if (enabled && !backgroundAllowed()) return
        backgroundEnabled = enabled; preferences.edit().putBoolean("background", enabled).apply()
        if (!enabled) stopAll()
        else if (voice.active) withService { updateNotification() }
    }
    fun enableWake() {
        if (screen.privateMode) return
        if (wakeArmed || transitioning || !backgroundAllowed()) return
        voice.clearFailure()
        backgroundEnabled = true; preferences.edit().putBoolean("background", true).apply()
        withService {
            val currentOwner = auth.currentUser?.takeIf { it.isEmailVerified }?.uid
            if (currentOwner == null || !wakeResume.arm(currentOwner)) { stopAll(); listeningError = "Could not save wake-listening consent. Check device storage and try again."; return@withService }
            wakeArmed = true
            if (!voice.active) armDetector()
        }
    }
    fun disableWake() {
        wakeResume.clear()
        wakeArmed = false; wakeState = "off"
        operation?.cancel()
        operation = scope.launch { transitioning = true; wake.stop(); transitioning = false; updateLifetime() }
    }
    private fun armDetector() {
        if (!wakeArmed || service == null) return
        operation?.cancel()
        operation = scope.launch {
            transitioning = true; wakeState = "loading"; updateNotification()
            wake.stop()
            if (!wakeArmed || service == null) { transitioning = false; return@launch }
            // Do not detect the tail of Orbit's own last reply as a new activation.
            delay(700)
            wake.start(ready = { wakeState = "armed"; transitioning = false; updateNotification() }, detected = {
                wakeState = "off"; android.util.Log.d("OrbitWake", "Wake phrase detected locally")
                startConversation(fromWake = true)
            }, failed = { message -> stopAll(); listeningError = message })
        }
    }
    fun startConversation(fromWake: Boolean = false, guidedSetup: Boolean = false) {
        if (screen.privateMode) return
        if (transitioning && !fromWake || voice.micOn || voice.busy) return
        listeningError = null
        val begin = {
            operation?.cancel()
            operation = scope.launch {
                transitioning = true; wakeState = "off"; wake.stop()
                voice.start(reminders, cards, workspace, if (guidedSetup && setup.progress.active) JSONObject(BuildConfig.SETUP_TOOL).getString("voiceWelcome") else null)
                transitioning = false
                if (fromWake) {
                    // The tone means capture is ready, not merely that the wake phrase matched.
                    while (voice.phase == "connecting") delay(50)
                    if (voice.micOn) {
                        runCatching {
                            voice.protectReadyTone()
                            val tone = ToneGenerator(AudioManager.STREAM_MUSIC, 35)
                            tone.startTone(ToneGenerator.TONE_PROP_ACK, 100)
                            scope.launch { delay(200); tone.release() }
                        }
                    }
                }
                updateNotification()
            }
            Unit
        }
        if (backgroundEnabled) withService(begin) else begin()
    }
    /** The user said or typed an end phrase: end the conversation, clear the old reply and say so where the status shows. */
    fun endByPhrase() { endConversation(); voice.markEnded() }
    /** [accepted] runs when the message was taken; [failed] runs with the reason when it wasn't, so the caller can restore the text. */
    fun sendText(text: String, accepted: () -> Unit = {}, failed: (String) -> Unit = {}) {
        ScreenPolicy.intent(text)?.let { screen.request(org.json.JSONObject().put("action", it).put("question", TextRules.take(TextRules.trim(text), 1000))); accepted(); return }
        if (screen.privateMode) { failed(""); return }
        if (isEndPhrase(text)) { accepted(); if (voice.active) voice.endWhenIdle() else endByPhrase(); return }
        // Orbit is still working: a yes or no counts at once and anything else waits its turn, so nothing is interrupted.
        if (voice.canQueue && !transitioning) { voice.sendText(text, reminders, cards, workspace, accepted, failed); return }
        if (voice.busy || transitioning) { failed(Composer.BUSY); return }
        chrome.cancelQueued()
        operation?.cancel()
        operation = scope.launch {
            transitioning = true; wakeState = "off"; wake.stop(); transitioning = false
            voice.sendText(text, reminders, cards, workspace, accepted, failed)
        }
    }
    /** End Live but keep an explicitly armed local wake listener. */
    fun endConversation() {
        operation?.cancel(); transitioning = false; chrome.cancelQueued(); voice.stop()
        if (wakeArmed) armDetector() else updateLifetime()
    }
    /** Notification Stop, sign-out, focus loss: no automatic re-arm. */
    fun stopAll() {
        wakeResume.clear()
        stopping = true
        wakeArmed = false; wakeState = "off"
        whenReady = null; serviceRequested = false; startDeadline?.cancel(); startDeadline = null
        operation?.cancel(); transitioning = false; chrome.clear(); voice.stop()
        val oldService = service; service = null; lastNotification = ""
        oldService?.finish()
        application.stopService(Intent(application, BackgroundVoiceService::class.java))
        operation = scope.launch { wake.stop(); stopping = false }
        syncWorkspacePolling()
    }
    fun releaseScreenModel(local: LocalScreenModel) { scope.launch { local.close() } }
    /** Close the server browser session (best effort) before the Firebase sign-out invalidates the token. */
    fun signOutBrowser(then: () -> Unit) { val store = browse; val taskStore = tasks; scope.launch { withTimeoutOrNull(3000) { store?.closeForSignOut() }; taskStore?.signOut(); then() } }
    fun openChrome() { chrome.openFromMenu()?.let { listeningError = it } }
    private fun updateLifetime() {
        if (service != null && !ListeningPolicy.keepService(backgroundEnabled, wakeArmed, voice.active)) {
            val previous = service; service = null; lastNotification = ""; previous?.finish()
            syncWorkspacePolling()
        } else updateNotification()
    }
    private fun updateNotification() {
        val text = when {
            wakeState == "loading" -> "Preparing local Hey Orbit detection…"
            wakeState == "armed" -> "Say Hey Orbit, then wait for the ready tone. On-device standby."
            voice.phase == "connecting" -> "Connecting to Orbit…"
            voice.phase == "speaking" -> if (voice.allowVoiceInterruptions) "Orbit is speaking. Voice interruptions are on." else "Orbit is speaking. Listening resumes after the reply."
            voice.phase == "working" -> "Orbit is working on your request."
            voice.micOn -> "Listening to your conversation. Audio is sent to Firebase."
            else -> "Orbit conversation is active."
        }
        if (text != lastNotification) { lastNotification = text; service?.showStatus(text) }
    }
}
