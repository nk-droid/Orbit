package com.orbit.app

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

@Composable fun OnboardingScreen(name: String, store: SetupStore, voice: VoiceViewModel, input: String, onInput: (String) -> Unit, onSend: () -> Unit, onVoice: () -> Unit, onLater: () -> Unit, onSignOut: () -> Unit, privateMode: Boolean, notice: String, content: @Composable () -> Unit) {
    val glass = orbitGlassPalette()
    val canTalk = !privateMode && (!voice.busy || voice.micOn)
    WelcomeLayout(phase = if (privateMode) "approval" else voice.phase, caption = if (store.stepId == "welcome" && name.isNotBlank()) "Good to have you, ${name.substringBefore(' ')}." else null,
        orbitEnabled = canTalk, orbitLabel = if (voice.micOn) "Stop listening" else "Talk with Orbit", onOrbit = onVoice, assistantActions = {
            if (!privateMode && voice.reply.isNotBlank()) Text(voice.reply, style = MaterialTheme.typography.bodyMedium, color = glass.muted, maxLines = 5, overflow = TextOverflow.Ellipsis)
            OutlinedButton(onClick = onVoice, enabled = canTalk) { Text(if (voice.micOn) "Stop listening" else "Talk with Orbit") }
            voice.error?.let { Text(it, color = glass.alert) }
        }) {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("${store.progress.index + 1} / ${store.steps.size}", Modifier.weight(1f), style = MaterialTheme.typography.labelSmall, color = glass.muted)
                TextButton(onClick = onSignOut) { Text("Sign out") }; TextButton(onClick = onLater) { Text("Set up later") }
            }
            LinearProgressIndicator(progress = { (store.progress.index + 1f) / store.steps.size }, modifier = Modifier.fillMaxWidth())
            content()
            if (notice.isNotBlank()) Text(notice, style = MaterialTheme.typography.bodySmall, color = glass.muted)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(value = input, onValueChange = { if (it.length <= 2000) onInput(it) }, placeholder = { Text("Or tell Orbit…") }, modifier = Modifier.weight(1f), enabled = !privateMode, singleLine = true)
                Button(onClick = onSend, enabled = !privateMode && input.isNotBlank() && !voice.busy) { Text("Send") }
            }
        }
    }
}
