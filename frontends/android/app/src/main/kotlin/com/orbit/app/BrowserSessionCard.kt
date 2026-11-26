package com.orbit.app

import android.graphics.BitmapFactory
import android.util.Base64
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.serialization.json.*
import org.json.JSONObject

private fun remaining(until: Double, nowMillis: Long): String {
    val seconds = maxOf(0L, (until - nowMillis / 1000.0).toLong())
    return if (seconds >= 60) "${seconds / 60} min" else "$seconds s"
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun BrowserSessionCard(store: BrowserSessionStore) {
    val glass = orbitGlassPalette()
    val context = LocalContext.current
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { delay(1000); now = System.currentTimeMillis() } }
    val session = store.session
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (session == null) { Text("The Orbit browser is closed.", style = MaterialTheme.typography.bodySmall); return@Column }
        val text = { key: String -> BrowserSessionModel.text(session, key) }
        val origin = text("origin")
        Text("${BrowserSessionModel.label(text("status"))} · ${origin ?: "No page yet"}", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        text("url")?.takeIf { it.isNotBlank() }?.let { Text((text("title")?.takeIf { t -> t.isNotBlank() }?.let { t -> "$t — " } ?: "") + it, Modifier.fillMaxWidth(), style = MaterialTheme.typography.bodySmall, fontFamily = orbitMono, maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis) }
        val shot = text("screenshot")
        val bitmap = remember(shot) {
            shot?.substringAfter("base64,", "")?.takeIf { it.isNotEmpty() }?.let { runCatching { Base64.decode(it, Base64.DEFAULT).let { bytes -> BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap() } }.getOrNull() }
        }
        bitmap?.let { Image(it, contentDescription = "Latest view of ${text("url") ?: "the Orbit browser"}", modifier = Modifier.fillMaxWidth().heightIn(max = 280.dp), contentScale = ContentScale.Fit) }
        Text(BrowserSessionModel.text(store.state, "notice") ?: BrowserSessionModel.notice, style = MaterialTheme.typography.labelSmall, color = glass.muted)
        BrowserSessionModel.pending(store.state).forEach { action ->
            key(BrowserSessionModel.text(action, "id")) {
                val isDialog = BrowserSessionModel.text(action, "tool") == "dialog"
                Column(Modifier.fillMaxWidth().semantics { contentDescription = if (isDialog) "The page is asking you to confirm" else "Browser action awaiting approval" }, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    HorizontalDivider(color = glass.warm.copy(alpha = 0.4f))
                    Text(BrowserSessionModel.describe(action), style = MaterialTheme.typography.titleSmall)
                    Text(Confirmations.CARD_HINT, style = MaterialTheme.typography.labelSmall, color = glass.muted)
                    Text("On ${BrowserSessionModel.text(action, "origin") ?: BrowserSessionModel.text(action, "url")} · expires in ${remaining((action["expiresAt"] as? JsonPrimitive)?.doubleOrNull ?: 0.0, now)}", style = MaterialTheme.typography.labelSmall, color = glass.muted)
                    FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.approve(action) }, voiceLabel = if (isDialog) "Accept" else "Approve") { Text(if (isDialog) "Accept" else "Approve") }
                        OrbitButton(enabled = !store.busy, onClick = { store.reject(action) }, voiceLabel = if (isDialog) "Dismiss" else "Reject") { Text(if (isDialog) "Dismiss" else "Reject") }
                    }
                }
            }
        }
        val sharing = (session["modelScreenshots"] as? JsonPrimitive)?.booleanOrNull == true
        if ((session["screenshotRequested"] as? JsonPrimitive)?.booleanOrNull == true && !sharing) Column(Modifier.fillMaxWidth().semantics { contentDescription = "Orbit wants to see this page" }, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            HorizontalDivider(color = glass.warm.copy(alpha = 0.4f))
            Text("Orbit wants to see this page", style = MaterialTheme.typography.titleSmall)
            Text(Confirmations.CARD_HINT, style = MaterialTheme.typography.labelSmall, color = glass.muted)
            Text("Screenshots of this signed-out browser would be sent to Gemini through Firebase AI Logic, only until you stop or the session ends. Your own screen and browser are never included.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
            FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) { OrbitButton(enabled = !store.busy, onClick = { store.allowScreenshots(true) }, voiceLabel = "Let Orbit see this browser") { Text("Let Orbit see this browser") }; OrbitButton(enabled = !store.busy, onClick = { store.allowScreenshots(false) }, voiceLabel = "Not now") { Text("Not now") } }
        }
        BrowserSessionModel.actions(store.state).filter { BrowserSessionModel.text(it, "status") != "pending_approval" }.take(4).forEach { action ->
            Text(BrowserSessionModel.describe(action) + " · " + BrowserSessionModel.label(BrowserSessionModel.text(action, "status")) + (BrowserSessionModel.text(action, "message")?.let { " · $it" } ?: ""), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        }
        (session["log"] as? JsonArray)?.takeLast(5)?.takeIf { it.isNotEmpty() }?.let { log ->
            Text("Steps: " + log.joinToString(" · ") { BrowserSessionModel.text(it.jsonObject, "summary") ?: "" }, style = MaterialTheme.typography.labelSmall, color = glass.muted)
        }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        val grant = (session["grants"] as? JsonArray)?.map { it.jsonObject }?.firstOrNull { BrowserSessionModel.text(it, "origin") == origin }
        if (origin != null) {
            if (grant != null) Text("Clicks allowed on $origin for ${remaining((grant["expiresAt"] as? JsonPrimitive)?.doubleOrNull ?: 0.0, now)}", style = MaterialTheme.typography.labelSmall, color = glass.muted)
            else OrbitButton(enabled = !store.busy, onClick = { store.grant(origin) }, modifier = Modifier.fillMaxWidth(), voiceLabel = null) /* card-only: the 10-minute grant is never named by voice */ { Text("Allow clicks on this site for 10 min", maxLines = 2) }
        }
        FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            // "Let Orbit see this browser" appears once: in the request above when Orbit asked, else here.
            if (sharing) OrbitButton(enabled = !store.busy, onClick = { store.allowScreenshots(false) }, voiceLabel = "Stop sharing screenshots") { Text("Stop sharing screenshots") }
            else if ((session["screenshotRequested"] as? JsonPrimitive)?.booleanOrNull != true) OrbitButton(enabled = !store.busy, onClick = { store.allowScreenshots(true) }, voiceLabel = "Let Orbit see this browser") { Text("Let Orbit see this browser") }
            BrowserSessionModel.safeWebUrl(text("url"))?.let { url ->
                OrbitButton(onClick = { runCatching { ChromeActions(context).openImmediately(JSONObject().put("action", "open").put("url", url)) } }, voiceLabel = "Open this page in Chrome ↗") { Text("Open this page in Chrome ↗") }
            }
            OrbitButton(enabled = !store.busy, onClick = { store.stop() }, voiceLabel = "Stop browsing") { Text("Stop browsing") }
        }
    }
}
