package com.orbit.app

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.*

@Composable fun SetupCard(store: SetupStore, workspace: WorkspaceStore, onVoice: () -> Unit, onNotifications: () -> Unit, onScreen: () -> Unit, stopVoice: () -> Unit, onWake: (() -> Unit)? = null, notificationStatus: String = "") {
    if (!store.progress.active) return
    val context = LocalContext.current
    val state = store.progress; val step = store.step; val id = store.stepId
    val glass = orbitGlassPalette()
    val canContinue = store.canContinue()
    Column(Modifier.widthIn(max = 560.dp).fillMaxWidth().orbitGlassSurface(glass).padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { Text("SET UP ORBIT · ${state.index + 1} OF 5", Modifier.weight(1f), style = MaterialTheme.typography.labelSmall, color = glass.accent); TextButton(onClick = { store.choose("dismiss") }) { Text("Later") } }
        Text(step.getValue("title").jsonPrimitive.content, style = MaterialTheme.typography.titleLarge)
        Text(step.getValue("prompt").jsonPrimitive.content, style = MaterialTheme.typography.bodyMedium)
        if (id == "google") {
            googleServiceLabels.forEach { (service, label) -> Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(service in state.services, { chosen ->
                    store.tool(buildJsonObject { put("action", "services"); put("step", "google"); put("services", JsonArray((if (chosen) state.services + service else state.services - service).map(::JsonPrimitive))) })
                })
                Text(label)
            } }
            Text(if (!workspace.status.has("configured")) "Google availability is not known yet. Keep the shared backend running, refresh, or skip for now." else if (!workspace.configured) "Google services are not configured by this Orbit host yet. You can skip and connect later." else "${workspace.connections.size} Google account(s) connected. You can add more.", color = glass.muted)
            Button(onClick = { store.choose("prepare"); workspace.connect(state.services) }, enabled = workspace.configured && !workspace.busy && state.services.isNotEmpty()) { Text("Connect Google account") }
            if (workspace.authorizationUrl.isNotEmpty() && workspace.authorizationServices.toSet() == state.services.toSet()) TextButton(onClick = { safeGoogleURL(workspace.authorizationUrl, true)?.let { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(it))) } }) { Text("Continue with Google ↗") }
            TextButton(onClick = workspace::refreshSetup, enabled = !workspace.busy) { Text("Refresh Google status") }
            if (workspace.error.isNotEmpty()) Text(workspace.error, color = glass.alert)
        }
        if (id == "notifications") { Text("The device timezone is detected automatically. Notifications are optional.", color = glass.muted); Button(onClick = { store.choose("prepare"); onNotifications() }) { Text("Enable notifications") }; Text(notificationStatus, style = MaterialTheme.typography.bodySmall, color = glass.muted) }
        if (id == "voice") {
            Text("Voice and typed chat use cloud Gemini Live. Microphone access starts only when you choose it.", color = glass.muted)
            Button(onClick = onVoice) { Text("Use voice") }
            onWake?.let { TextButton(onClick = it) { Text("Enable Hey Orbit (optional)") } }
        }
        if (id == "screen") { Text("Images and answers stay on this device. Opening setup does not approve capture.", color = glass.muted); Button(onClick = { store.choose("prepare"); onScreen() }) { Text("Open screen setup") } }
        if (id == "done") Text("Connected Google accounts: ${workspace.connections.size}. Reopen Set up Orbit from the account menu to revisit skipped choices.")
        if (state.actionRequested) Text("Use the button above to finish. Google consent and OS permissions need your interaction.", color = glass.accent)
        if (canContinue) Button(onClick = { store.choose("next") }, modifier = Modifier.fillMaxWidth()) { Text(if (id == "done") "Finish setup" else "Continue") }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (state.index > 0) TextButton(onClick = { store.choose("back") }) { Text("Back") }
            if (id != "done") TextButton(onClick = { store.choose("skip") }) { Text("Skip for now") }
        }
        TextButton(onClick = onVoice) { Text("Talk through setup") }
        Text("Choose an option, type a reply, or tap Talk through setup and answer by voice. Say Skip for now or Back at any step.", style = MaterialTheme.typography.bodySmall, color = glass.muted)
        if (state.error.isNotEmpty()) Text(state.error, color = glass.alert)
    }
}
