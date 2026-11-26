package com.orbit.app

import android.content.Intent
import android.content.Context
import android.provider.DocumentsContract
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp

@Composable fun ScreenAwarenessPanel(screen: ScreenAwareness) {
    val context = LocalContext.current
    val modelContract = remember { object : ActivityResultContracts.OpenDocument() {
        override fun createIntent(context: Context, input: Array<String>): Intent = super.createIntent(context, input)
            .putExtra(DocumentsContract.EXTRA_INITIAL_URI, DocumentsContract.buildDocumentUri("com.android.externalstorage.documents", "primary:Download/Orbit"))
    } }
    val model = rememberLauncherForActivityResult(modelContract) { uri -> uri?.let { screen.importModel(it) } }
    val busy = screen.phase in listOf("preparing", "choosing", "analyzing")
    Card(Modifier.fillMaxWidth().padding(18.dp)) {
        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            val pending = screen.pending
            Text(if (pending != null) "Allow screen access for this session?" else "Local screen awareness", style = MaterialTheme.typography.titleLarge)
            Text("On this phone · no cloud processing", style = MaterialTheme.typography.labelMedium)
            if (pending != null) {
                Text("Allow Orbit to analyze the screen/app you choose for this app session? Later screenshots and watch requests reuse this approval and source.")
                Text("Cloud voice and Hey Orbit stop before analysis. Done keeps access; Stop screen access revokes it. Approval is cleared when Orbit is reinitialized or you sign out.")
            } else Text(when (screen.phase) {
                "preparing" -> "Preparing the local model…"
                "choosing" -> "Choose a source in Android’s picker."
                "reconnect" -> "Session approval is remembered. Choose an OS source to reconnect."
                "analyzing" -> "Analyzing locally…"
                "sharing" -> "Watching locally · Done pauses analysis and keeps screen access."
                "result" -> "Local answer · session screen access stays available."
                else -> "Local analysis needs attention."
            })
            OutlinedTextField(value = screen.question, onValueChange = { screen.question = TextRules.take(it, 1000) }, enabled = !busy, label = { Text("Question for the local model") }, modifier = Modifier.fillMaxWidth())
            if (screen.engine == "nano") Text("Gemini Nano on this phone (Firebase AI Logic, on-device only).")
            else if (screen.modelSelected) Text("Local vision model installed · verified again before use.")
            if (GeminiNano.state == "downloading") Text("Downloading Gemini Nano… ${if (GeminiNano.totalBytes > 0) "${100 * GeminiNano.downloadedBytes / GeminiNano.totalBytes}%" else ""}", style = MaterialTheme.typography.bodySmall)
            if (GeminiNano.error.isNotEmpty()) Text(GeminiNano.error, style = MaterialTheme.typography.bodySmall)
            if (!screen.modelSelected) {
                // One primary action: Gemini Nano when this phone can download it, otherwise the FastVLM model.
                val nano = GeminiNano.state == "downloadable"
                OrbitButton(kind = OrbitButtonKind.Primary, enabled = !screen.importing && GeminiNano.state != "downloading", onClick = if (nano) screen::downloadNano else screen::downloadModel, voiceLabel = if (screen.importing) "Installing local model · ${screen.modelProgress}%" else "Set up local model") { Text(if (screen.importing) "Installing local model · ${screen.modelProgress}%" else "Set up local model") }
                Text("Import a model file", Modifier.heightIn(min = 48.dp).wrapContentHeight(androidx.compose.ui.Alignment.CenterVertically).clickable(enabled = !screen.importing, role = androidx.compose.ui.semantics.Role.Button) { model.launch(arrayOf("*/*")) },
                    style = MaterialTheme.typography.bodySmall.copy(textDecoration = androidx.compose.ui.text.style.TextDecoration.Underline), color = MaterialTheme.colorScheme.primary)
                Text(if (nano) "Gemini Nano is downloaded through Android and runs only on this phone." else "FastVLM-0.5B.litertlm (about 1.1 GB) installs in Orbit’s private storage. An in-app download stores one copy.", style = MaterialTheme.typography.bodySmall)
            }
            if (pending != null) {
                Text("Say yes or no, or use the buttons. Android’s screen picker still needs a tap.", style = MaterialTheme.typography.bodySmall)
                OrbitButton(kind = OrbitButtonKind.Quiet, onClick = screen::finish, voiceLabel = "Cancel") { Text("Cancel") }
                if (!pending.valid(pending.id, screen.owner, android.os.SystemClock.elapsedRealtime())) OrbitButton(onClick = { val question = screen.question; screen.request(org.json.JSONObject().put("action", pending.mode).put("question", question)) }, voiceLabel = "Request fresh confirmation") { Text("Request fresh confirmation") }
                OrbitButton(kind = OrbitButtonKind.Primary, enabled = screen.modelSelected && !screen.importing, onClick = { context.startActivity(Intent(context, ScreenCaptureConsentActivity::class.java).putExtra("request_id", pending.id)) }, voiceLabel = "Allow screen access for this session") { Text("Allow screen access for this session") }
            } else {
                if (screen.answer.isNotEmpty()) Text(screen.answer)
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text("Read answers aloud on this phone", Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                    Switch(screen.readAloud, screen::chooseReadAloud)
                }
                if (screen.speechNote.isNotEmpty()) Text(screen.speechNote, style = MaterialTheme.typography.bodySmall)
                if (screen.sourceReady) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        OrbitButton(kind = OrbitButtonKind.Primary, enabled = !busy, onClick = { screen.startAnalysis("snapshot") }, voiceLabel = "Analyze screen") { Text("Analyze screen") }
                        OrbitButton(enabled = !busy, onClick = { screen.startAnalysis("stream") }, voiceLabel = "Watch screen") { Text("Watch screen") }
                    }
                } else if (screen.sessionApproved && !busy) OrbitButton(kind = OrbitButtonKind.Primary, enabled = screen.modelSelected && !screen.importing, onClick = { context.startActivity(Intent(context, ScreenCaptureConsentActivity::class.java).putExtra("request_id", screen.sourceRequestId)) }, voiceLabel = "Choose screen source") { Text("Choose screen source") }
                Text("Local models can miss small text. Analysis cannot execute actions. The visible sharing notification stays on until you stop access.", style = MaterialTheme.typography.bodySmall)
                OrbitButton(kind = OrbitButtonKind.Primary, onClick = screen::finish, voiceLabel = "Done · keep screen access") { Text("Done · keep screen access") }
                OrbitButton(kind = OrbitButtonKind.Destructive, onClick = screen::stop, voiceLabel = "Stop screen access") { Text("Stop screen access") }
            }
            if (screen.error.isNotEmpty()) Text(screen.error, color = MaterialTheme.colorScheme.error)
        }
    }
}
