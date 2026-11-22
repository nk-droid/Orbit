package com.orbit.app

import android.Manifest
import android.os.Bundle
import android.os.Build
import android.content.Intent
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.enableEdgeToEdge
import androidx.activity.SystemBarStyle
import androidx.lifecycle.ViewModelProvider
import androidx.compose.animation.core.*
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.*
import kotlinx.coroutines.launch
import java.time.Instant

class MainActivity : ComponentActivity() {
    private lateinit var runtime: OrbitRuntime
    private lateinit var account: AccountViewModel
    private var openReminders by mutableStateOf(false)
    private var notificationId by mutableStateOf<String?>(null)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(statusBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT), navigationBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT))
        runtime = (application as OrbitApplication).runtime
        HybridTask.install(this)
        account = ViewModelProvider(this)[AccountViewModel::class.java]
        openReminders = intent.getBooleanExtra("open_reminders", false)
        notificationId = intent.getStringExtra("reminder_id")
        checkWakeDiagnostics(intent, runtime)
        checkScreenDiagnostics(this, intent, runtime)
        checkNanoDiagnostics(this, intent, runtime)
        setContent {
            val dark = true
            val glass = orbitGlassPalette()
            val colors = (if (dark) darkColorScheme() else lightColorScheme()).copy(
                primary = glass.accent, onPrimary = glass.canvas,
                background = glass.canvas, onBackground = glass.ink,
                surface = glass.surface, onSurface = glass.ink, onSurfaceVariant = glass.muted,
            )
            MaterialTheme(colorScheme = colors.copy(error = glass.alert), typography = orbitTypography()) {
                CompositionLocalProvider(LocalContentColor provides glass.ink) {
                    AccountGate(account) { key(account.userId) { CompositionLocalProvider(LocalMemory provides runtime.memory?.let { store -> MemoryUi(store, runtime::continueConversation) { runtime.settingsRequest = "learned" } }) { OrbitWorkspace(runtime, account, openReminders, notificationId) { openReminders = false } } } }
                }
            }
        }
    }
    override fun onStart() { super.onStart(); runtime.enter() }
    override fun onResume() {
        super.onResume()
        if (::runtime.isInitialized) { runtime.reminders.refreshAlerts(); runtime.reminders.syncNow() }
    }
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        checkWakeDiagnostics(intent, runtime)
        checkScreenDiagnostics(this, intent, runtime)
        checkNanoDiagnostics(this, intent, runtime)
        if (intent.getBooleanExtra("open_reminders", false)) { notificationId = intent.getStringExtra("reminder_id"); openReminders = true }
    }
    override fun onStop() {
        if (!isChangingConfigurations) runtime.leave()
        super.onStop()
    }
}

@Composable
private fun OrbitWorkspace(runtime: OrbitRuntime, account: AccountViewModel, openReminders: Boolean, notificationId: String?, opened: () -> Unit) {
    val context = LocalContext.current
    val glass = orbitGlassPalette()
    val voice = runtime.voice
    val screen = runtime.screen
    val reminders = runtime.reminders
    val cards = runtime.cards
    val setup = runtime.setup
    val workspace = runtime.workspace ?: return
    var input by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var menu by remember { mutableStateOf(false) }
    var confirmSignOut by remember { mutableStateOf(false) }
    var panel by remember { mutableStateOf<String?>(null) }
    var memoryFilter by remember { mutableStateOf("") }
    LaunchedEffect(runtime.settingsRequest) { runtime.settingsRequest?.let { memoryFilter = it; panel = "settings"; runtime.settingsRequest = null } }
    val scope = rememberCoroutineScope()
    // "Near me" asks for approximate location the first time, never at launch.
    var locationAnswer by remember { mutableStateOf<((Boolean) -> Unit)?>(null) }
    val locationPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted -> locationAnswer?.invoke(granted); locationAnswer = null }
    DisposableEffect(runtime) { runtime.locationHelper.requestPermission = { answer -> locationAnswer = answer; locationPermission.launch(android.Manifest.permission.ACCESS_COARSE_LOCATION) }; onDispose { runtime.locationHelper.requestPermission = null } }
    var now by remember { mutableStateOf(java.time.LocalDateTime.now()) }
    LaunchedEffect(Unit) { while (true) { now = java.time.LocalDateTime.now(); kotlinx.coroutines.delay(30_000) } }
    val running = runtime.transitioning || voice.micOn || voice.phase in listOf("connecting", "working", "speaking")
    val awaiting = cards.visible.any { it.workspace?.optString("status") in listOf("pending", "confirmation_required") }
    val phase = if (screen.privateMode) if (screen.phase == "analyzing") "working" else "approval" else if (awaiting && voice.phase in listOf("idle", "standby", "listening")) "approval" else if (runtime.transitioning) "connecting" else if (runtime.wakeState == "armed" && !voice.active) "standby" else voice.phase
    val stateLabel = if (screen.privateMode) "Local screen mode" else if (phase == "approval") "Awaiting review" else if (phase == "error") "Needs attention" else if (runtime.wakeState == "armed" && !voice.active) "Say Hey Orbit" else phase.replaceFirstChar(Char::uppercase)
    var guidedVoice by remember { mutableStateOf(false) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) runtime.startConversation(guidedSetup = guidedVoice) else voice.permissionDenied()
        guidedVoice = false
    }
    val alerts = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        reminders.refreshAlerts(); notice = ReminderNotifications.status(context)
        if (setup.progress.active && setup.stepId == "notifications" && ReminderNotifications.enabled(context)) setup.choose("next")
    }
    var backgroundAction by remember { mutableStateOf("") }
    val backgroundPermissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (backgroundAction == "wake") runtime.enableWake() else runtime.configureBackground(true)
        backgroundAction = ""
    }
    fun requestBackground(action: String) {
        backgroundAction = action
        val needed = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) needed.add(Manifest.permission.POST_NOTIFICATIONS)
        backgroundPermissions.launch(needed.toTypedArray())
        notice = if (action == "wake") "Say Hey Orbit, wait for the ready tone, then speak. Standby audio stays on this phone." else "An active conversation can continue when you switch apps. Use the listening notification to stop it."
    }
    fun toggleVoice() { if (screen.privateMode) return; if (running) runtime.endConversation() else permission.launch(Manifest.permission.RECORD_AUDIO) }
    fun talkThroughSetup() {
        if (voice.micOn) runtime.endConversation() else { guidedVoice = true; permission.launch(Manifest.permission.RECORD_AUDIO) }
        notice = ""
    }
    fun enableNotifications() {
        if (Build.VERSION.SDK_INT >= 33 && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) alerts.launch(Manifest.permission.POST_NOTIFICATIONS)
        else context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName))
    }
    val setupCard: @Composable () -> Unit = {
        SetupCard(setup, workspace, ::talkThroughSetup, ::enableNotifications,
            { screen.request(org.json.JSONObject().put("action", "snapshot")) }, runtime::stopAll,
            { requestBackground("wake") }, reminders.alertStatus, runtime::openChrome) { scope.launch { val result = runtime.locationHelper.coarse(); notice = if (result is CoarseLocation.Ok) "Approximate location works for nearby searches this session. It isn’t saved." else (result as CoarseLocation.Unavailable).message } }
    }
    fun send() {
        val value = input
        if (screen.privateMode || value.isBlank() || voice.busy) return
        runtime.sendText(value) { if (input == value) input = "" }; notice = ""
    }
    LaunchedEffect(openReminders, notificationId, reminders.items, reminders.online) {
        if (openReminders) {
            val item = reminders.items.find { it.id == notificationId }
            notice = item?.let { "Reminder: ${it.title} — ${it.dueLabel}" } ?: "Ask Orbit about your reminders."
            if (item != null || notificationId == null || reminders.online) opened()
        }
    }
    if (panel == "conversation") ConversationDialog(runtime.record, runtime.memory) { panel = null }
    if (panel == "about") AboutGoogleDialog { panel = null }
    if (panel == "settings") androidx.compose.ui.window.Dialog(onDismissRequest = { panel = null }, properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surface) {
            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) { Text("Settings", style = MaterialTheme.typography.titleLarge); Spacer(Modifier.weight(1f)); OrbitButton(kind = OrbitButtonKind.Primary, onClick = { panel = null }) { Text("Done") } }
                SettingsGroup("Account")
                Text("Signed in as ${account.email}", style = MaterialTheme.typography.bodyMedium)
                OrbitButton(onClick = { panel = null; setup.restart() }) { Text("Set up Orbit again") }
                runtime.memory?.let { store -> SettingsGroup("Memory"); MemorySettingsSection(store, memoryFilter) }
                SettingsGroup("Voice")
                SettingsSwitch("Allow voice interruptions", if (voice.allowVoiceInterruptions) "You can speak over Orbit. Headphones help prevent echo." else "Orbit finishes speaking before it listens again.", voice.allowVoiceInterruptions) { voice.setVoiceInterruptions(it) }
                SettingsSwitch("Background conversation", "Keeps a conversation going with the screen off. Android shows a notification while it runs.", runtime.backgroundEnabled) { if (it) requestBackground("background") else runtime.configureBackground(false) }
                SettingsSwitch("Hey Orbit · local wake phrase", "Listens on this phone for the wake phrase. Nothing leaves the phone until you say it.", runtime.wakeArmed) { if (it) requestBackground("wake") else runtime.disableWake() }
                SettingsGroup("Notifications and sync")
                OrbitButton(onClick = { enableNotifications() }) { Text("Enable notifications") }
                OrbitButton(onClick = { context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)) }) { Text("Notification settings") }
                if (!ReminderNotifications.precise(context)) OrbitButton(onClick = { ReminderNotifications.requestPrecise(context) }) { Text("Allow precise alert timing") }
                OrbitButton(onClick = { reminders.syncNow(); notice = "Sync requested." }) { Text("Sync saved changes" + if (reminders.queue.isNotEmpty()) " (${reminders.queue.size})" else "") }
                SettingsGroup("Privacy")
                val hybridContext = androidx.compose.ui.platform.LocalContext.current
                var hybridFallback by remember { mutableStateOf(HybridTask.cloudFallbackAllowed(hybridContext)) }
                SettingsSwitch(HybridTaskModel.settingLabel, HybridTaskModel.settingHelp + if (hybridFallback) " This phone has no on-device model for these yet, so they run in the cloud and say so." else " Off: these features don’t run on this phone.", hybridFallback) { HybridTask.setCloudFallback(hybridContext, it); hybridFallback = it }
                SettingsGroup("Screen")
                Text(if (screen.sessionApproved) "Screen access: on for this session" else "Screen access: off", style = MaterialTheme.typography.bodyMedium)
                if (screen.sessionApproved) OrbitButton(kind = OrbitButtonKind.Destructive, onClick = { screen.stop() }) { Text("Stop screen access") }
                SettingsGroup("Google content")
                Text(GoogleModel.aboutText, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
    if (confirmSignOut) AlertDialog(onDismissRequest = { confirmSignOut = false }, title = { Text("Sign out with pending changes?") },
        text = { Text("Local unsynced reminder changes will be discarded. Synced reminders stay in your account.") },
        confirmButton = { OrbitButton(kind = OrbitButtonKind.Destructive, onClick = { confirmSignOut = false; screen.stop(); runtime.stopAll(); voice.reset(); runtime.signOutBrowser { account.signOut() } }) { Text("Discard and sign out") } },
        dismissButton = { OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { confirmSignOut = false }) { Text("Keep working") } })
    if (setup.progress.active) {
        OnboardingScreen(account.name, setup, voice, input, { input = it }, ::send, ::talkThroughSetup,
            onLater = { screen.stop(); runtime.endConversation(); setup.choose("dismiss") },
            onSignOut = { if (reminders.queue.isNotEmpty() || runtime.tasks?.outbox?.isNotEmpty() == true) confirmSignOut = true else { screen.stop(); runtime.stopAll(); voice.reset(); runtime.signOutBrowser { account.signOut() } } },
            privateMode = screen.privateMode, notice = notice) {
            if (screen.privateMode) ScreenAwarenessPanel(screen)
            else { setupCard(); if (cards.visible.isNotEmpty()) TaskCards(cards, reminders, workspace, runtime::stopAll, runtime.browse, runtime.workflows, runtime.tasks, { panel = "conversation" }, notion = runtime.notion, github = runtime.github, group = runtime.group) }
        }
        return
    }
    Box(Modifier.fillMaxSize()) {
        OrbitGlassBackdrop()
        BoxWithConstraints(Modifier.fillMaxSize().systemBarsPadding().imePadding()) {
            val wide = maxWidth >= 700.dp
            val showDate = maxWidth > 360.dp
            Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
                Row(Modifier.fillMaxWidth().height(52.dp).padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OrbitLogo(Modifier.size(26.dp)); Text("ORBIT", fontFamily = orbitDisplay, fontSize = 12.sp, letterSpacing = 2.sp)
                    Spacer(Modifier.weight(1f))
                    if (wide) Text("VOICE · ${stateLabel.uppercase()}", fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                    if (showDate) Text(now.format(java.time.format.DateTimeFormatter.ofPattern("dd MMM")).uppercase(), fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                    Text(now.format(java.time.format.DateTimeFormatter.ofPattern("HH:mm")), fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                    OrbitIconButton(onClick = { workspace.showAccounts() }, description = "Google accounts and tasks", size = 36.dp, modifier = Modifier.semantics { contentDescription = "Google accounts and tasks" }) { OrbitSettingsGlyph(glass.muted) }
                    Box {
                        OrbitIconButton(onClick = { menu = true }, description = "Account and controls", size = 36.dp, modifier = Modifier.semantics { contentDescription = "Account and controls" }) {
                            Text(account.email.take(1).uppercase(), fontFamily = orbitMono, fontSize = 10.sp, modifier = Modifier.size(28.dp).border(1.dp, glass.accent.copy(alpha = 0.5f), CircleShape).wrapContentSize())
                        }
                        DropdownMenu(menu, { menu = false }) {
                            Text(account.email, Modifier.padding(horizontal = 16.dp, vertical = 12.dp), style = MaterialTheme.typography.labelSmall)
                            DropdownMenuItem(text = { Text("Settings") }, onClick = { menu = false; memoryFilter = ""; panel = "settings" })
                            MenuGroup("Open")
                            DropdownMenuItem(text = { Text("Google accounts and tasks") }, onClick = { menu = false; workspace.showAccounts() })
                            DropdownMenuItem(text = { Text("Notion workspaces") }, onClick = { menu = false; runtime.notion?.showAccounts() })
                            DropdownMenuItem(text = { Text("GitHub accounts") }, onClick = { menu = false; runtime.github?.showAccounts() })
                            DropdownMenuItem(text = { Text("Saved workflows") }, onClick = { menu = false; runtime.workflows?.show() })
                            DropdownMenuItem(text = { Text("Orbit browser") }, onClick = { menu = false; runtime.browse?.show() })
                            DropdownMenuItem(text = { Text("Conversation") }, onClick = { menu = false; panel = "conversation" })
                            MenuGroup("Screen")
                            DropdownMenuItem(text = { Text("See my screen") }, onClick = { menu = false; screen.request(org.json.JSONObject().put("action", "snapshot")) })
                            DropdownMenuItem(text = { Text("Watch my screen") }, onClick = { menu = false; screen.request(org.json.JSONObject().put("action", "stream")) })
                            if (screen.sessionApproved) DropdownMenuItem(text = { Text("Stop screen access") }, onClick = { menu = false; screen.stop() })
                            MenuGroup("Chrome")
                            DropdownMenuItem(text = { Text("Open Chrome") }, onClick = { menu = false; runtime.openChrome() })
                            if (cards.cards.isNotEmpty()) MenuGroup("Cards")
                            if (cards.visible.isNotEmpty()) DropdownMenuItem(text = { Text("Minimize all cards") }, onClick = { menu = false; cards.minimizeAll() })
                            if (cards.cards.any { it.minimized }) DropdownMenuItem(text = { Text("Restore all cards") }, onClick = { menu = false; cards.restoreAll() })
                            if (cards.cards.isNotEmpty()) DropdownMenuItem(text = { Text("Close all cards") }, onClick = { menu = false; cards.closeAll() })
                            HorizontalDivider()
                            if (runtime.wakeArmed || voice.active) DropdownMenuItem(text = { Text("Stop all listening") }, onClick = { menu = false; runtime.stopAll(); notice = "All listening is off." })
                            if (voice.active) DropdownMenuItem(text = { Text("End conversation") }, onClick = { menu = false; runtime.endConversation() })
                            DropdownMenuItem(text = { Text("Sign out") }, onClick = { menu = false; if (reminders.queue.isNotEmpty() || runtime.tasks?.outbox?.isNotEmpty() == true) confirmSignOut = true else { screen.stop(); runtime.stopAll(); voice.reset(); runtime.signOutBrowser { account.signOut() } } })
                        }
                    }
                }
                HorizontalDivider(color = glass.muted.copy(alpha = 0.16f))
                androidx.activity.compose.BackHandler(enabled = cards.maximizedId != null && !screen.privateMode) { cards.unmaximize() }
                if (screen.privateMode) { Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())) { ScreenAwarenessPanel(screen) } }
                else OrbitStage(cards, reminders, workspace, runtime::stopAll, runtime.browse, runtime.workflows, runtime.tasks, { panel = "conversation" }, runtime.notion, runtime.github, phase, stateLabel, voice.reply, runtime.listeningError ?: voice.error ?: account.error,
                    notice.ifBlank { reminders.message }, running, ::toggleVoice, Modifier.weight(1f), group = runtime.group)
                CardUndo(cards)
                TaskCardShelf(cards)
                HorizontalDivider(color = glass.muted.copy(alpha = 0.16f))
                Column(Modifier.fillMaxWidth().background(glass.surface.copy(alpha = 0.35f)).padding(horizontal = 14.dp, vertical = 10.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                        if (wide) {
                            OrbitPresence(phase, Modifier.size(46.dp), small = true)
                            Column(Modifier.width(144.dp)) { Text(stateLabel.uppercase(), fontFamily = orbitDisplay, fontSize = 11.sp, color = if (phase == "approval") glass.warm else glass.accent); Text(runtime.microphoneLabel, fontSize = 11.sp, color = glass.muted) }
                        }
                        Row(Modifier.weight(1f).heightIn(min = 54.dp).background(glass.canvas.copy(alpha = 0.7f), RoundedCornerShape(6.dp)).border(1.dp, glass.accent.copy(alpha = 0.28f), RoundedCornerShape(6.dp)).padding(start = 16.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                            BasicTextField(input, { if (it.length <= 2000) input = it }, modifier = Modifier.weight(1f).semantics { contentDescription = "Message Orbit" }, singleLine = true, enabled = !screen.privateMode,
                                textStyle = TextStyle(fontFamily = orbitBody, fontSize = 14.sp, color = glass.ink), cursorBrush = SolidColor(glass.accent),
                                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send), keyboardActions = KeyboardActions(onSend = { send() }),
                                decorationBox = { inner -> Box(Modifier.fillMaxWidth().padding(vertical = 14.dp)) { if (input.isEmpty()) Text("Type to Orbit…", fontFamily = orbitBody, fontSize = 14.sp, color = glass.muted); inner() } })
                            OrbitIconButton(onClick = { toggleVoice() }, description = if (running) "End conversation" else "Use microphone", size = 44.dp, modifier = Modifier.semantics { contentDescription = if (running) "End conversation" else "Use microphone" }) { MicGlyph(voice.micOn || runtime.wakeState == "armed", if (voice.micOn || runtime.wakeState == "armed") glass.warm else glass.accent) }
                            OrbitIconButton(onClick = { send() }, description = "Send message", kind = OrbitButtonKind.Primary, enabled = !screen.privateMode && input.isNotBlank() && !voice.busy, size = 40.dp, modifier = Modifier.semantics { contentDescription = "Send message" }) { Text("→", fontSize = 20.sp) }
                        }
                    }
                    if (!wide) Text(runtime.microphoneLabel, Modifier.padding(top = 8.dp), fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                }
            }
        }
    }
}

@Composable private fun OrbitSettingsGlyph(color: Color) {
    Canvas(Modifier.size(18.dp)) {
        val unit = size.width / 24f
        for ((y,x) in listOf(6f to 15f, 12f to 8f, 18f to 17f)) {
            drawLine(color, Offset(3f*unit,y*unit),Offset((x-2.5f)*unit,y*unit),1.3f*unit)
            drawLine(color, Offset((x+2.5f)*unit,y*unit),Offset(21f*unit,y*unit),1.3f*unit)
            drawCircle(color,2.5f*unit,Offset(x*unit,y*unit),style=Stroke(1.3f*unit))
        }
    }
}

@Composable
private fun MicGlyph(on: Boolean, color: Color) {
    Canvas(Modifier.size(20.dp)) {
        val unit = size.width / 24f
        drawRoundRect(color, Offset(9 * unit, 2 * unit), Size(6 * unit, 12 * unit), CornerRadius(3 * unit), style = Stroke(1.6f * unit))
        drawArc(color, 0f, 180f, false, Offset(5 * unit, 4 * unit), Size(14 * unit, 14 * unit), style = Stroke(1.6f * unit, cap = StrokeCap.Round))
        drawLine(color, Offset(12 * unit, 18 * unit), Offset(12 * unit, 22 * unit), 1.6f * unit, cap = StrokeCap.Round)
        if (on) drawLine(color, Offset(2 * unit, 2 * unit), Offset(22 * unit, 22 * unit), 1.6f * unit, cap = StrokeCap.Round)
    }
}
@Composable private fun MenuGroup(title: String) {
    Text(title.uppercase(), Modifier.padding(start = 16.dp, top = 10.dp, bottom = 2.dp), style = MaterialTheme.typography.labelSmall, letterSpacing = 1.5.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
}
@Composable private fun SettingsGroup(title: String) {
    Text(title.uppercase(), Modifier.padding(top = 18.dp), style = MaterialTheme.typography.labelSmall, letterSpacing = 1.5.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
}
@Composable private fun SettingsSwitch(title: String, detail: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) { Text(title, style = MaterialTheme.typography.bodyMedium); Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        Switch(checked, onChange)
    }
}
