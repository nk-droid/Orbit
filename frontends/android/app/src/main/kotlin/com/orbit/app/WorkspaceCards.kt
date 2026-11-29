package com.orbit.app

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import org.json.JSONObject
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
fun GoogleAccountsCard(store: WorkspaceStore, stopVoice: () -> Unit) {
    val context = LocalContext.current
    var services by remember { mutableStateOf(googleServiceLabels.keys.toSet()) }
    // Refresh when the card appears and when the app returns to the foreground.
    LaunchedEffect(Unit) { store.refreshSetup() }
    OnForeground { store.refreshSetup() }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(store.status.optString("message", "Loading Google connection status…"), style = MaterialTheme.typography.bodySmall)
        val notice = store.status.optJSONObject("disclosure")
        if (notice != null && !notice.optBoolean("accepted")) Column(Modifier.orbitInset(orbitGlassPalette().accent), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(notice.optString("title"), style = MaterialTheme.typography.titleSmall); Text(notice.optString("text"), style = MaterialTheme.typography.bodySmall)
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.acceptDisclosure() }, voiceLabel = notice.optString("accept")) { Text(notice.optString("accept")) }
        }
        Text("Connect Google accounts independently of your Orbit sign-in. Choose an account before a task.", style = MaterialTheme.typography.labelSmall)
        Column(Modifier.orbitInset(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        googleServiceLabels.forEach { (id, label) -> Row(verticalAlignment = Alignment.CenterVertically) {
            OrbitCheckbox(id in services, { services = if (id in services) services - id else services + id }); Text(label, style = MaterialTheme.typography.bodySmall)
        } }
        }
        store.connections.forEach { row -> key(row.getString("id")) {
            val id = row.getString("id")
            var label by remember(row.optString("label")) { mutableStateOf(row.optString("label")) }
            Column(Modifier.orbitInset(if (store.selected == id) orbitGlassPalette().accent else null), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                RadioButton(store.selected == id, { store.selected = id }, colors = orbitRadioColors()); Text(row.optString("label"), style = MaterialTheme.typography.titleSmall)
            }
            SelectionContainer { Text(row.optString("email"), style = MaterialTheme.typography.bodySmall) }
            Text((row.optJSONArray("services")?.let { list -> (0 until list.length()).map { googleServiceLabels[list.getString(it)] ?: list.getString(it) } } ?: emptyList()).joinToString(" · "), style = MaterialTheme.typography.labelSmall)
            OrbitDisclosure("Manage") {
                OrbitTextField(value = label, onValueChange = { label = it.take(80) }, label = { Text("Account label") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                Row { OrbitButton(enabled = !store.busy && label.isNotBlank(), onClick = { store.rename(id, label) }, voiceLabel = "Save label") { Text("Save label") }; OrbitButton(enabled = !store.busy && services.isNotEmpty(), onClick = { store.connect(services.toList(), id) }, voiceLabel = "Reconnect") { Text("Reconnect") }
                OrbitButton(kind = OrbitButtonKind.Destructive, enabled = !store.busy, onClick = { store.disconnect(id) }, voiceLabel = "Disconnect") { Text("Disconnect") } }
            }
            }
        } }
        Column(Modifier.orbitInset(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        OrbitButton(kind = OrbitButtonKind.Primary, enabled = store.configured && !store.busy && services.isNotEmpty() && store.status.optJSONObject("disclosure")?.optBoolean("accepted") != false, onClick = { store.connect(services.toList()) }, voiceLabel = "Add Google account") { Text("Add Google account") }
        }
        safeGoogleURL(store.authorizationUrl, true)?.let { url ->
            OrbitButton(kind = OrbitButtonKind.Primary, onClick = { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }, voiceLabel = "Continue with Google ↗") { Text("Continue with Google ↗") }
            Text("Return here after consent. This link expires in ten minutes.", style = MaterialTheme.typography.labelSmall)
        }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    }
}
@Composable
fun WorkspaceActionCard(row: JSONObject, store: WorkspaceStore, stopVoice: () -> Unit) {
    val preview = row.optJSONObject("preview")
    if (row.optString("service") == "gmail" && preview?.has("emailPreview") == true && !row.optBoolean("readOnly") && row.optString("status") != "confirmation_required") { EmailReviewCard(row, store); return }
    if (row.optString("service") == "chat" && preview?.has("chatPreview") == true && !row.optBoolean("readOnly") && row.optString("status") != "confirmation_required") { ChatReviewCard(row, store); return }
    GenericActionCard(row, store, stopVoice)
}
@Composable
private fun GenericActionCard(row: JSONObject, store: WorkspaceStore, stopVoice: () -> Unit) {
    val context = LocalContext.current
    val status = row.optString("status")
    val confirmation = row.optJSONObject("confirmation")
    var values by remember(confirmation?.optString("challengeId")) { mutableStateOf<Map<String, String>>(emptyMap()) }
    var flags by remember(confirmation?.optString("challengeId")) { mutableStateOf<Map<String, Boolean>>(emptyMap()) }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        SelectionContainer { Text("${googleServiceLabels[row.optString("service")] ?: "Google"} · ${row.optString("label")} · ${row.optString("account")}", style = MaterialTheme.typography.labelSmall) }
        val view = remember(row.toString()) { runCatching { GoogleModel.viewOf(kotlinx.serialization.json.Json.parseToJsonElement(row.toString()) as kotlinx.serialization.json.JsonObject) }.getOrNull() }
        if (view != null) Text(GoogleModel.viewTitle(view), style = MaterialTheme.typography.titleSmall) else Text(row.optString("tool"), style = MaterialTheme.typography.titleSmall)
        Text(status.replace('_', ' ').replaceFirstChar(Char::uppercase), style = MaterialTheme.typography.labelMedium)
        if (status == "pending") {
            Text("Review this exact change. It runs only after you approve here.", style = MaterialTheme.typography.bodySmall)
            val expiry = Instant.ofEpochSecond(row.optLong("expiresAt")).atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("HH:mm"))
            Text("Review expires $expiry", style = MaterialTheme.typography.labelSmall)
        }
        if (status == "failed") Text(row.optJSONObject("result")?.let { it.optString("message").ifBlank { it.optJSONArray("content")?.optJSONObject(0)?.optString("text").orEmpty() } }?.ifBlank { null } ?: "Google refused this change. Nothing was changed.", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        if (status == "unknown") Text("The outcome is unknown. Check Google before requesting another change.", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        if (!row.optBoolean("readOnly")) row.optJSONObject("preview")?.takeIf { it.length() > 0 }?.let { WorkspaceData(it) }
        if (view != null) GoogleViewBody(view)
        OrbitDisclosure("Details") {
            if (!row.optBoolean("readOnly")) { Text("Exact arguments", style = MaterialTheme.typography.labelMedium); WorkspaceData(row.optJSONObject("arguments") ?: JSONObject()) }
            if (view == null) row.optJSONObject("result")?.let { Text("Google response", style = MaterialTheme.typography.labelMedium); WorkspaceData(it) }
            else row.optJSONObject("result")?.let { Text("Google response", style = MaterialTheme.typography.labelMedium); WorkspaceData(it) }
        }
        if (status == "pending") Row {
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.action(row, "approve") }, voiceLabel = "Approve change") { Text("Approve change") }
            OrbitButton(enabled = !store.busy, onClick = { store.action(row, "cancel") }, voiceLabel = "Cancel") { Text("Cancel") }
        }
        if (status == "confirmation_required" && confirmation != null) {
            Text("Google needs confirmation", style = MaterialTheme.typography.titleSmall)
            SelectionContainer { Text(confirmation.optString("message"), style = MaterialTheme.typography.bodySmall) }
            val fields = confirmation.optJSONObject("requestedSchema")?.optJSONObject("properties") ?: JSONObject()
            if (confirmation.optString("mode") == "url") {
                safeGoogleURL(confirmation.optString("url"))?.let { url -> OrbitButton(onClick = { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }, voiceLabel = "Open Google confirmation ↗") { Text("Open Google confirmation ↗") } }
                Text("Finish on Google, then continue here.", style = MaterialTheme.typography.labelSmall)
            } else fields.keys().asSequence().toList().forEach { key ->
                val field = fields.getJSONObject(key)
                if (field.optString("type") == "boolean") Row(verticalAlignment = Alignment.CenterVertically) {
                    OrbitCheckbox(flags[key] == true, { flags = flags + (key to it) }); Text(field.optString("title", key), style = MaterialTheme.typography.bodySmall)
                } else {
                    OrbitTextField(value = values[key] ?: "", onValueChange = { values = values + (key to it.take(4000)) }, label = { Text(field.optString("title", key)) }, modifier = Modifier.fillMaxWidth())
                    field.optJSONArray("enum")?.let { Text("Choices: $it", style = MaterialTheme.typography.labelSmall) }
                }
                if (field.has("description")) Text(field.optString("description"), style = MaterialTheme.typography.labelSmall)
            }
            OrbitButton(enabled = !store.busy, onClick = {
                val content = JSONObject()
                fields.keys().asSequence().forEach { key ->
                    when (fields.getJSONObject(key).optString("type")) {
                        "boolean" -> content.put(key, flags[key] == true)
                        "integer" -> values[key]?.toLongOrNull()?.let { content.put(key, it) }
                        "number" -> values[key]?.toDoubleOrNull()?.takeIf { it.isFinite() }?.let { content.put(key, it) }
                        else -> values[key]?.takeIf { it.isNotEmpty() }?.let { content.put(key, it) }
                    }
                }
                store.confirm(row, "accept", content)
            }, voiceLabel = if (confirmation.optString("mode") == "url") "I finished on Google" else "Confirm with Google") { Text(if (confirmation.optString("mode") == "url") "I finished on Google" else "Confirm with Google") }
            OrbitButton(enabled = !store.busy, onClick = { store.confirm(row, "decline") }, voiceLabel = "Decline") { Text("Decline") }
        }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        Text("Content from Google is shown as data. Dismissing this card does not cancel the task.", style = MaterialTheme.typography.labelSmall)
    }
}
@Composable private fun WorkspaceData(value: JSONObject) {
    SelectionContainer { Text(value.toString(2), Modifier.fillMaxWidth().heightIn(max = 240.dp).verticalScroll(rememberScrollState()).padding(8.dp), style = MaterialTheme.typography.bodySmall, fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace) }
}
