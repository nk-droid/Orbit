package com.orbit.app
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.*
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
/** Notion cards (spec §9). Wording comes from notion-intents.json `labels`, in the same order as the web cards. */
private fun L(key: String) = NotionModel.label(key)
private val pretty = Json { prettyPrint = true }
private fun text(value: JsonElement?, key: String) = NotionModel.text(value, key)
/** Open in Notion: a plain ACTION_VIEW on a link that passed [NotionModel.safeNotionURL]; no package is forced. */
@Composable
private fun OpenInNotion(url: String?, stopVoice: () -> Unit) {
    val context = LocalContext.current
    val safe = NotionModel.safeNotionURL(url) ?: return
    OrbitButton(onClick = { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, voiceLabel = L("openInNotion")) { Text(L("openInNotion")) }
}
@Composable
fun NotionAccountsCard(store: NotionStore, stopVoice: () -> Unit) {
    val context = LocalContext.current
    var labels by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var readOnly by remember { mutableStateOf(false) }
    val disclosure = NotionModel.obj(store.status, "disclosure")
    // Refresh when the card appears and when the app returns to the foreground.
    LaunchedEffect(Unit) { store.refreshStatus() }
    OnForeground { store.refreshStatus() }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(text(store.status, "message") ?: "Loading Notion connection status…", style = MaterialTheme.typography.bodySmall)
        if (disclosure != null && !NotionModel.flag(disclosure, "accepted") && store.configured) Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(text(disclosure, "title") ?: "", style = MaterialTheme.typography.titleSmall); Text(text(disclosure, "text") ?: "", style = MaterialTheme.typography.bodySmall)
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.acceptDisclosure() }, voiceLabel = text(disclosure, "accept") ?: "") { Text(text(disclosure, "accept") ?: "") }
        }
        Text(L("intro"), style = MaterialTheme.typography.labelSmall)
        store.connections.forEach { row ->
            val id = text(row, "id") ?: return@forEach
            key(id) {
                val connected = text(row, "status") == "connected"
                val current = labels[id] ?: text(row, "label") ?: ""
                Column(Modifier.orbitInset(if (store.selected == id) orbitGlassPalette().accent else null), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    RadioButton(store.selected == id, { store.selected = id }, enabled = connected, colors = orbitRadioColors()); Text(text(row, "label") ?: "", style = MaterialTheme.typography.titleSmall)
                }
                Text((text(row, "workspaceName") ?: "") + (text(row, "userName")?.takeIf { it.isNotEmpty() }?.let { ", $it" } ?: ""), style = MaterialTheme.typography.bodySmall)
                if (text(row, "status") == "reconnect_required") Text(L("reconnectNote"), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                OrbitDisclosure("Manage") {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        OrbitCheckbox(NotionModel.flag(row, "readOnly"), { store.setReadOnly(id, it) }, enabled = !store.busy, voiceLabel = L("readOnly")); Text(L("readOnly"), style = MaterialTheme.typography.bodySmall)
                    }
                    OrbitTextField(value = current, onValueChange = { labels = labels + (id to TextRules.take(it, 80)) }, label = { Text(L("labelPlaceholder")) }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                    Row {
                        OrbitButton(enabled = !store.busy && current.isNotBlank(), onClick = { store.rename(id, current) }, voiceLabel = L("saveLabel")) { Text(L("saveLabel")) }
                        OrbitButton(enabled = !store.busy, onClick = { store.connect(connectionId = id) }, voiceLabel = L("reconnect")) { Text(L("reconnect")) }
                    }
                    Row {
                        OrbitButton(enabled = !store.busy && connected, onClick = { store.checkConnection(id) }, voiceLabel = L("check")) { Text(L("check")) }
                        OrbitButton(kind = OrbitButtonKind.Destructive, enabled = !store.busy, onClick = { store.disconnect(id) }, voiceLabel = L("disconnect")) { Text(L("disconnect")) }
                    }
                }
                }
            }
        }
        Column(Modifier.orbitInset(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) { OrbitCheckbox(readOnly, { readOnly = it }, voiceLabel = L("readOnly")); Text(L("readOnly"), style = MaterialTheme.typography.bodySmall) }
        Row {
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = store.configured && !store.busy && (disclosure == null || NotionModel.flag(disclosure, "accepted")), onClick = { store.connect(readOnly = readOnly) }, voiceLabel = L("connect")) { Text(L("connect")) }
        }
        }
        NotionModel.safeAuthorizationURL(store.authorizationUrl.ifEmpty { null })?.let { url ->
            OrbitButton(kind = OrbitButtonKind.Primary, onClick = { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, voiceLabel = L("continue")) { Text(L("continue")) }
            Text(L("continueHint"), style = MaterialTheme.typography.labelSmall)
        }
        Text(L("removeHint"), style = MaterialTheme.typography.labelSmall)
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    }
}
@Composable
fun NotionReviewCard(row: JsonObject, store: NotionStore, stopVoice: () -> Unit) {
    val id = text(row, "id") ?: ""
    val preview = NotionModel.obj(row, "preview")
    val status = text(row, "status") ?: ""
    val tier = text(row, "tier") ?: ""
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Notion, ${text(row, "label") ?: ""}, ${text(row, "workspace") ?: ""}", style = MaterialTheme.typography.labelSmall)
        Text(text(preview, "summary") ?: "", style = MaterialTheme.typography.titleSmall)
        Text((NotionModel.label("tiers", tier) ?: tier) + ", " + (NotionModel.label("status", status) ?: status.replace('_', ' ')), style = MaterialTheme.typography.labelMedium)
        NotionModel.list(preview, "targets").forEach { target ->
            val path = NotionModel.pathText((target as? JsonObject)?.get("path")); val location = text(target, "location") ?: "unknown"
            Column {
                Text(text(target, "title") ?: text(target, "id") ?: "", style = MaterialTheme.typography.bodyMedium)
                Text((if (path.isNotEmpty()) "$path, " else "") + (NotionModel.label("locations", location) ?: location), style = MaterialTheme.typography.labelSmall)
                OpenInNotion(text(target, "url"), stopVoice)
            }
        }
        NotionModel.list(preview, "warnings").forEach { warning -> Text((warning as? JsonPrimitive)?.contentOrNull ?: "", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        text(preview, "body")?.takeIf { it.isNotEmpty() }?.let { DocOr(preview?.get("bodyDoc"), it, open = rememberRichOpen(stopVoice)) }
        (preview?.get("properties") as? JsonObject)?.let { CodeBlock(pretty.encodeToString(JsonObject.serializer(), it), "json") }
        NotionModel.list(preview, "attendees").takeIf { it.isNotEmpty() }?.let { Text("Attendees: " + it.joinToString(", ") { a -> (a as? JsonPrimitive)?.contentOrNull ?: "" }, style = MaterialTheme.typography.bodySmall) }
        if (text(row, "intent") == "trash") Text(L("restorable"), style = MaterialTheme.typography.labelSmall)
        if (status == "pending") {
            val expires = (row["expiresAt"] as? JsonPrimitive)?.doubleOrNull?.let { DateTimeFormatter.ofLocalizedTime(FormatStyle.MEDIUM).format(Instant.ofEpochSecond(it.toLong()).atZone(ZoneId.systemDefault())) }
            Text(L("pendingNote") + (expires?.let { " Review expires $it." } ?: ""), style = MaterialTheme.typography.bodySmall)
            text(row, "approvalPrompt")?.takeIf { it.isNotEmpty() }?.let { Text("“$it”", style = MaterialTheme.typography.bodyMedium, fontStyle = FontStyle.Italic) }
            Text(L("voiceHint"), style = MaterialTheme.typography.labelSmall)
            Row {
                OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.approve(row, "card") }, voiceLabel = L("approve")) { Text(L("approve")) }
                Spacer(Modifier.width(8.dp))
                OrbitButton(enabled = !store.busy, onClick = { store.cancel(row) }, voiceLabel = L("reject")) { Text(L("reject")) }
            }
        }
        NotionModel.obj(row, "result")?.let { done ->
            val message = text(done, "message")?.takeIf { it.isNotEmpty() }
            if (status == "succeeded" && message != null) { Text(message, style = MaterialTheme.typography.bodyMedium); OpenInNotion(text(done, "url"), stopVoice) }
            if (status == "failed" && message != null) Text(message, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        }
        if (status != "pending") text(row, "approvedVia")?.let { via -> NotionModel.label("approvedVia", via)?.let { Text(it, style = MaterialTheme.typography.labelSmall) } }
        if (status == "unknown") {
            Text(L("unknownNote"), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            OrbitButton(enabled = !store.busy, onClick = { store.check(row) }, voiceLabel = L("checkNotion")) { Text(L("checkNotion")) }
        }
        val raw = row["arguments"]; val outcome = row["result"]?.takeIf { it !is JsonNull }
        if (raw != null || outcome != null) OrbitDisclosure("Details") {
            raw?.let { Text(L("exactArguments"), style = MaterialTheme.typography.labelMedium); CodeBlock(pretty.encodeToString(JsonElement.serializer(), it), "json") }
            outcome?.let { Text(L("result"), style = MaterialTheme.typography.labelMedium); CodeBlock(pretty.encodeToString(JsonElement.serializer(), it), "json") }
        }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
@Composable
fun NotionListCard(data: JsonObject, stopVoice: () -> Unit) {
    val items = NotionModel.list(data, "items")
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (items.isEmpty()) Text(text(data, "text") ?: "Nothing found.", style = MaterialTheme.typography.bodyMedium)
        items.forEach { item ->
            val path = NotionModel.pathText((item as? JsonObject)?.get("path"))
            val properties = (item as? JsonObject)?.get("properties") as? JsonObject
            val safe = NotionModel.safeNotionURL(text(item, "url"))
            val context = LocalContext.current
            Column(if (safe == null) Modifier.fillMaxWidth() else Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(role = androidx.compose.ui.semantics.Role.Button, onClickLabel = L("openInNotion")) { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }) {
                Text(text(item, "title") ?: "Untitled", style = MaterialTheme.typography.titleSmall)
                val place = listOfNotNull(text(item, "section"), path.ifEmpty { null }).joinToString(", ")
                if (place.isNotEmpty()) Text(place, style = MaterialTheme.typography.labelSmall)
                properties?.let { p -> Text(p.entries.take(4).joinToString(", ") { (k, v) -> "$k: " + ((v as? JsonPrimitive)?.contentOrNull ?: v.toString()) }, style = MaterialTheme.typography.labelSmall) }
            }
        }
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
/** intent=pages: one section per page, read in parallel (spec: parallel-tools §4.4). Failed pages show their message. */
@Composable
fun NotionPagesCard(data: JsonObject, stopVoice: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
        NotionModel.list(data, "items").forEach { item ->
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(text(item, "title") ?: text(item, "id") ?: "Notion page", style = MaterialTheme.typography.titleSmall)
                if (text(item, "status") == "succeeded") {
                    val path = NotionModel.pathText((item as? JsonObject)?.get("path")); val edited = text(item, "lastEdited")
                    if (path.isNotEmpty() || edited != null) Text(listOfNotNull(path.ifEmpty { null }, edited?.let { "edited $it" }).joinToString(", "), style = MaterialTheme.typography.labelSmall)
                    DocOr((item as? JsonObject)?.get("doc"), text(item, "markdown")?.takeIf { it.isNotEmpty() }, open = rememberRichOpen(stopVoice), moreHint = L("openInNotion"))
                } else Text(L("pageFailed") + (text(item, "message")?.let { ": $it" } ?: "."), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                OpenInNotion(text(item, "url"), stopVoice)
            }
        }
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
@Composable
fun NotionPageCard(data: JsonObject, stopVoice: () -> Unit) {
    val path = NotionModel.pathText(data["path"]); val edited = text(data, "lastEdited")
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (path.isNotEmpty() || edited != null) Text(listOfNotNull(path.ifEmpty { null }, edited?.let { "edited $it" }).joinToString(", "), style = MaterialTheme.typography.labelSmall)
        DocOr(data["doc"], text(data, "markdown")?.takeIf { it.isNotEmpty() }, open = rememberRichOpen(stopVoice), moreHint = L("openInNotion"))
        NotionModel.list(data, "comments").forEach { comment ->
            val author = if (NotionModel.flag(comment, "byYou")) "You" else text(comment, "author") ?: "Someone"
            Text("$author: ${text(comment, "text") ?: ""}", style = MaterialTheme.typography.bodySmall)
        }
        OpenInNotion(text(data, "url"), stopVoice)
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
