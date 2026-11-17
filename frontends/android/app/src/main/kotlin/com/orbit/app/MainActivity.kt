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
                    AccountGate(account) { key(account.userId) { OrbitWorkspace(runtime, account, openReminders, notificationId) { openReminders = false } } }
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
            { requestBackground("wake") }, reminders.alertStatus, runtime::openChrome)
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
    if (confirmSignOut) AlertDialog(onDismissRequest = { confirmSignOut = false }, title = { Text("Sign out with pending changes?") },
        text = { Text("Local unsynced reminder changes will be discarded. Synced reminders stay in your account.") },
        confirmButton = { TextButton(onClick = { confirmSignOut = false; screen.stop(); runtime.stopAll(); voice.reset(); account.signOut() }) { Text("Discard and sign out") } },
        dismissButton = { TextButton(onClick = { confirmSignOut = false }) { Text("Keep working") } })
    if (setup.progress.active) {
        OnboardingScreen(account.name, setup, voice, input, { input = it }, ::send, ::talkThroughSetup,
            onLater = { screen.stop(); runtime.endConversation(); setup.choose("dismiss") },
            onSignOut = { if (reminders.queue.isNotEmpty()) confirmSignOut = true else { screen.stop(); runtime.stopAll(); voice.reset(); account.signOut() } },
            privateMode = screen.privateMode, notice = notice) {
            if (screen.privateMode) ScreenAwarenessPanel(screen)
            else { setupCard(); if (cards.visible.isNotEmpty()) TaskCards(cards, reminders, workspace, runtime::stopAll) }
        }
        return
    }
    Box(Modifier.fillMaxSize()) {
        OrbitGlassBackdrop()
        BoxWithConstraints(Modifier.fillMaxSize().systemBarsPadding().imePadding()) {
            val compact = maxHeight < 520.dp
            val hasCards = cards.visible.isNotEmpty()
            val beside = hasCards && (maxWidth >= 840.dp || maxWidth >= 600.dp && maxHeight < 500.dp)
            val wide = maxWidth >= 700.dp
            val showDate = maxWidth > 360.dp
            Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
                Row(Modifier.fillMaxWidth().height(52.dp).padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OrbitLogo(Modifier.size(26.dp)); Text("ORBIT", fontFamily = orbitDisplay, fontSize = 12.sp, letterSpacing = 2.sp)
                    Spacer(Modifier.weight(1f))
                    if (wide) Text("VOICE · ${stateLabel.uppercase()}", fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                    if (showDate) Text(now.format(java.time.format.DateTimeFormatter.ofPattern("dd MMM")).uppercase(), fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                    Text(now.format(java.time.format.DateTimeFormatter.ofPattern("HH:mm")), fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                    IconButton(onClick = { workspace.showAccounts() }, modifier = Modifier.size(36.dp).semantics { contentDescription = "Google accounts and tasks" }) { OrbitSettingsGlyph(glass.muted) }
                    Box {
                        TextButton(onClick = { menu = true }, modifier = Modifier.size(36.dp).semantics { contentDescription = "Account and controls" }, contentPadding = PaddingValues(0.dp)) {
                            Text(account.email.take(1).uppercase(), fontFamily = orbitMono, fontSize = 10.sp, modifier = Modifier.size(28.dp).border(1.dp, glass.accent.copy(alpha = 0.5f), CircleShape).wrapContentSize())
                        }
                        DropdownMenu(menu, { menu = false }) {
                            Text(account.email, Modifier.padding(horizontal = 16.dp, vertical = 12.dp), style = MaterialTheme.typography.labelSmall)
                            DropdownMenuItem(text = { Text("Set up Orbit") }, onClick = { menu = false; setup.restart() })
                            DropdownMenuItem(text = { Text("Google accounts and tasks") }, onClick = { menu = false; workspace.showAccounts() })
                            DropdownMenuItem(text = { Text("See my screen") }, onClick = { menu = false; screen.request(org.json.JSONObject().put("action", "snapshot")) })
                            DropdownMenuItem(text = { Text("Watch my screen") }, onClick = { menu = false; screen.request(org.json.JSONObject().put("action", "stream")) })
                            if (screen.sessionApproved) DropdownMenuItem(text = { Text("Stop screen access") }, onClick = { menu = false; screen.stop() })
                            DropdownMenuItem(text = { Text("Open Chrome") }, onClick = { menu = false; runtime.openChrome() })
                            DropdownMenuItem(text = { Text("Allow voice interruptions") }, trailingIcon = { Checkbox(voice.allowVoiceInterruptions, null) }, onClick = { menu = false; voice.setVoiceInterruptions(!voice.allowVoiceInterruptions); notice = if (voice.allowVoiceInterruptions) "You can speak over Orbit. Headphones help prevent echo." else "Orbit finishes speaking before listening again." })
                            DropdownMenuItem(text = { Text("Background conversation") }, trailingIcon = { Checkbox(runtime.backgroundEnabled, null) }, onClick = { menu = false; if (runtime.backgroundEnabled) runtime.configureBackground(false) else requestBackground("background") })
                            DropdownMenuItem(text = { Text("Hey Orbit · local wake phrase") }, trailingIcon = { Checkbox(runtime.wakeArmed, null) }, onClick = { menu = false; if (runtime.wakeArmed) runtime.disableWake() else requestBackground("wake") })
                            if (runtime.wakeArmed || voice.active) DropdownMenuItem(text = { Text("Stop all listening") }, onClick = { menu = false; runtime.stopAll(); notice = "All listening is off." })
                            DropdownMenuItem(text = { Text("Enable notifications") }, onClick = {
                                menu = false
                                enableNotifications()
                            })
                            DropdownMenuItem(text = { Text("Notification settings") }, onClick = { menu = false; context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)) })
                            if (!ReminderNotifications.precise(context)) DropdownMenuItem(text = { Text("Allow precise alert timing") }, onClick = { menu = false; ReminderNotifications.requestPrecise(context) })
                            DropdownMenuItem(text = { Text("Sync saved changes") }, onClick = { menu = false; reminders.syncNow(); notice = "Sync requested." })
                            if (cards.cards.isNotEmpty()) DropdownMenuItem(text = { Text("Clear task cards") }, onClick = { menu = false; cards.clear() })
                            if (voice.active) DropdownMenuItem(text = { Text("End conversation") }, onClick = { menu = false; runtime.endConversation() })
                            DropdownMenuItem(text = { Text("Sign out") }, onClick = { menu = false; if (reminders.queue.isNotEmpty()) confirmSignOut = true else { screen.stop(); runtime.stopAll(); voice.reset(); account.signOut() } })
                        }
                    }
                }
                HorizontalDivider(color = glass.muted.copy(alpha = 0.16f))
                val content: @Composable (Boolean) -> Unit = { tight ->
                    OrbitPresencePanel(phase, stateLabel, voice.reply, runtime.listeningError ?: voice.error ?: account.error, notice.ifBlank { reminders.message }, tight, running, ::toggleVoice)
                    val conflict = reminders.queue.firstOrNull { it.has("error") }
                    if (conflict != null) {
                        Text(conflict.optString("error"), style = MaterialTheme.typography.bodySmall, color = glass.alert)
                        TextButton(onClick = { reminders.perform { reminders.discard(conflict.getString("id")) } }) { Text("Use latest saved version") }
                    }
                }
                if (screen.privateMode) { Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())) { ScreenAwarenessPanel(screen) } }
                else if (beside) {
                    Row(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 24.dp), horizontalArrangement = Arrangement.spacedBy(24.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), horizontalAlignment = Alignment.CenterHorizontally) { content(compact) }
                        Column(Modifier.weight(1f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(vertical = 20.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp)) { TaskCards(cards, reminders, workspace, runtime::stopAll) }
                    }
                } else {
                    Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = if (!hasCards) Alignment.Center else Alignment.TopCenter) {
                        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 22.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                            content(hasCards || compact)
                            if (cards.visible.isNotEmpty()) { Spacer(Modifier.height(24.dp)); TaskCards(cards, reminders, workspace, runtime::stopAll) }
                        }
                    }
                }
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
                            IconButton(onClick = { toggleVoice() }, modifier = Modifier.size(44.dp).semantics { contentDescription = if (running) "End conversation" else "Use microphone" }) { MicGlyph(voice.micOn || runtime.wakeState == "armed", if (voice.micOn || runtime.wakeState == "armed") glass.warm else glass.accent) }
                            FilledIconButton(onClick = { send() }, enabled = !screen.privateMode && input.isNotBlank() && !voice.busy, shape = RoundedCornerShape(4.dp), modifier = Modifier.size(40.dp).semantics { contentDescription = "Send message" }) { Text("→", fontSize = 20.sp) }
                        }
                    }
                    if (!wide) Text(runtime.microphoneLabel, Modifier.padding(top = 8.dp), fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
                }
            }
        }
    }
}

@Composable private fun OrbitPresencePanel(phase: String, label: String, reply: String, error: String?, notice: String, compact: Boolean, running: Boolean, toggle: () -> Unit) {
    val glass = orbitGlassPalette()
    Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = if (compact) 4.dp else 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        if (!compact) { Text("PERSONAL ASSISTANT", fontFamily = orbitMono, fontSize = 9.sp, letterSpacing = 2.5.sp, color = glass.muted); Spacer(Modifier.height(36.dp)) }
        FilledTonalIconButton(onClick = toggle, modifier = Modifier.size(if (compact) 112.dp else 256.dp).semantics { contentDescription = if (running) "End Orbit conversation" else "Talk to Orbit" }, colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = Color.Transparent)) { OrbitPresence(phase) }
        Spacer(Modifier.height(if (compact) 18.dp else 35.dp))
        Text(label.uppercase(), fontFamily = orbitDisplay, fontSize = if (compact) 11.sp else 13.sp, letterSpacing = 3.sp, color = if (phase == "approval") glass.warm else if (phase == "error") glass.alert else glass.accent)
        Spacer(Modifier.height(if (compact) 12.dp else 20.dp))
        Box(Modifier.heightIn(max = if (compact) 80.dp else 150.dp).verticalScroll(rememberScrollState()).then(if (reply.isNotEmpty() && error == null) Modifier.borderStart(glass.accent.copy(alpha = 0.55f)).padding(start = 14.dp) else Modifier)) {
            Text(error ?: reply.ifBlank { "Type a thought. Or tap Orbit to talk." }, fontFamily = if (reply.isNotEmpty() && error == null) orbitDisplay else orbitBody, fontSize = if (compact || reply.isEmpty()) 14.sp else 17.sp, textAlign = if (reply.isEmpty()) androidx.compose.ui.text.style.TextAlign.Center else androidx.compose.ui.text.style.TextAlign.Start, color = if (error != null) glass.alert else if (reply.isEmpty()) glass.muted else glass.ink)
        }
        if (notice.isNotBlank()) Text(notice, Modifier.padding(top = 14.dp), style = MaterialTheme.typography.bodySmall, color = glass.muted, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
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
