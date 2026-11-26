package com.orbit.app

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.*

@Composable fun SetupCard(store: SetupStore, workspace: WorkspaceStore, onVoice: () -> Unit, onNotifications: () -> Unit, onScreen: () -> Unit, stopVoice: () -> Unit, onWake: (() -> Unit)? = null, notificationStatus: String = "", onBrowser: () -> Unit = {}, onLocation: () -> Unit = {}) {
    if (!store.progress.active) return
    val context = LocalContext.current
    val state = store.progress; val step = store.step; val id = store.stepId
    val glass = orbitGlassPalette()
    val canContinue = store.canContinue()
    // Google status refreshes by itself when this step appears and when the app returns to the foreground.
    LaunchedEffect(id) { if (id == "google") workspace.refreshSetup() }
    OnForeground { if (id == "google") workspace.refreshSetup() }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(step.getValue("title").jsonPrimitive.content, style = MaterialTheme.typography.titleLarge)
        Text(step.getValue("prompt").jsonPrimitive.content, style = MaterialTheme.typography.bodyMedium)
        if (id == "google") {
            googleServiceLabels.forEach { (service, label) -> Row(verticalAlignment = Alignment.CenterVertically) {
                OrbitCheckbox(service in state.services, { chosen ->
                    store.tool(buildJsonObject { put("action", "services"); put("step", "google"); put("services", JsonArray((if (chosen) state.services + service else state.services - service).map(::JsonPrimitive))) })
                })
                Text(label)
            } }
            Text(if (!workspace.status.has("configured")) "Google availability is not known yet. Keep the shared backend running, or skip for now." else if (!workspace.configured) "Google is not configured yet. You can skip this step." else "${workspace.connections.size} Google account(s) connected. You can add more.", color = glass.muted)
            OrbitButton(kind = OrbitButtonKind.Primary, onClick = { store.choose("prepare"); workspace.connect(state.services) }, enabled = workspace.configured && !workspace.busy && state.services.isNotEmpty(), voiceLabel = "Connect Google account") { Text("Connect Google account") }
            if (workspace.authorizationUrl.isNotEmpty() && workspace.authorizationServices.toSet() == state.services.toSet()) OrbitButton(onClick = { safeGoogleURL(workspace.authorizationUrl, true)?.let { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(it))) } }, voiceLabel = "Continue with Google ↗") { Text("Continue with Google ↗") }
            if (workspace.error.isNotEmpty()) Text(workspace.error, color = glass.alert)
        }
        if (id == "notifications") { Text("Reminder times follow this device’s timezone.", color = glass.muted); OrbitButton(kind = OrbitButtonKind.Primary, onClick = { store.choose("prepare"); onNotifications() }, voiceLabel = "Enable notifications") { Text("Enable notifications") }; Text(notificationStatus, style = MaterialTheme.typography.bodySmall, color = glass.muted) }
        if (id == "voice") {
            Text("Voice uses cloud AI. The microphone starts when you choose it.", color = glass.muted)
            OrbitButton(kind = OrbitButtonKind.Primary, onClick = onVoice, voiceLabel = "Use voice") { Text("Use voice") }
            onWake?.let { OrbitButton(onClick = it, voiceLabel = "Enable Hey Orbit (optional)") { Text("Enable Hey Orbit (optional)") } }
        }
        if (id == "location") { Text("Asked only now, on your tap. Orbit rounds it to about 1 km before use and doesn’t save it.", color = glass.muted); OrbitButton(kind = OrbitButtonKind.Primary, onClick = { store.choose("prepare"); onLocation() }, voiceLabel = step.getValue("button").jsonPrimitive.content) { Text(step.getValue("button").jsonPrimitive.content) } }
        if (id == "screen") { Text("Images and answers stay on this device. Opening setup does not approve capture.", color = glass.muted); OrbitButton(kind = OrbitButtonKind.Primary, onClick = { store.choose("prepare"); onScreen() }, voiceLabel = "Open screen setup") { Text("Open screen setup") } }
        if (id == "browser") { Text("Android uses the current Chrome profile. Named desktop profiles and Guest are available on desktop.", color = glass.muted); OrbitButton(kind = OrbitButtonKind.Primary, onClick = onBrowser, voiceLabel = "Open Chrome") { Text("Open Chrome") } }
        if (id == "done") Text("Connected Google accounts: ${workspace.connections.size}. You can add accounts or revisit integrations from your account menu whenever you like.")
        if (state.actionRequested) Text("Use the button above to finish. Google consent and OS permissions need your interaction.", color = glass.accent)
        if (canContinue) OrbitButton(kind = OrbitButtonKind.Primary, onClick = { store.choose("next") }, modifier = Modifier.fillMaxWidth(), voiceLabel = if (id == "done") "Start using Orbit" else if (id == "welcome") "Connect my apps" else "Continue") { Text(if (id == "done") "Start using Orbit" else if (id == "welcome") "Connect my apps" else "Continue") }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (state.index > 0) OrbitButton(onClick = { store.choose("back") }, voiceLabel = "Back") { Text("Back") }
            if (id != "done") OrbitButton(onClick = { store.choose("skip") }, voiceLabel = "Skip for now") { Text("Skip for now") }
        }
        if (state.error.isNotEmpty()) Text(state.error, color = glass.alert)
    }
}
