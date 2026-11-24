package com.orbit.app
import kotlinx.coroutines.launch
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.serialization.json.*
import org.json.JSONObject
private fun str(value: JsonElement?, key: String) = GoogleModel.text(value, key) ?: ""
private fun list(value: JsonElement?, key: String) = (value as? JsonObject)?.get(key) as? JsonArray ?: JsonArray(emptyList())
private fun person(value: JsonElement?) = str(value, "name").let { name -> if (name.isNotBlank()) "$name <${str(value, "email")}>" else str(value, "email").ifBlank { "Unknown sender" } }
/** "Open in Google Maps" uses ACTION_VIEW without a package, after the host check, so the Maps app or the browser answers. */
@Composable private fun MapsLink(label: String, url: String?) {
    val context = LocalContext.current; val safe = GoogleModel.mapsUrl(url) ?: return
    OrbitButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, contentPadding = PaddingValues(horizontal = 4.dp)) { Text(label) }
}
@Composable fun MapsResultCard(card: JsonObject, onSources: () -> Unit) {
    val glass = orbitGlassPalette(); val kind = str(card, "kind")
    val sources = list(card, "sources").map { it.jsonObject }
    @Composable fun Sources() {
        Column {
            Text(GoogleModel.sourceLabel + sources.joinToString("") { " · " + str(it, "title") }, style = MaterialTheme.typography.labelSmall, color = glass.muted)
            @OptIn(ExperimentalLayoutApi::class) FlowRow(verticalArrangement = Arrangement.spacedBy(2.dp)) { sources.forEach { MapsLink(str(it, "title"), str(it, "url").ifBlank { null }) }; OrbitButton(onClick = onSources, contentPadding = PaddingValues(horizontal = 4.dp)) { Text("Sources") } }
        }
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (kind == "route") {
            Text(str(card, "duration").ifBlank { "No route found" } + str(card, "distance").let { if (it.isBlank()) "" else " · $it" } + " · ${str(card, "mode").lowercase()}" + if (card["trafficAware"]?.jsonPrimitive?.booleanOrNull == true) " · with live traffic" else "", style = MaterialTheme.typography.titleSmall)
            Text("Distance and time only. Open Google Maps for directions.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
            Sources(); MapsLink("Open in Google Maps ↗", str(card, "openUrl").ifBlank { null })
        } else if (kind == "weather") {
            str(card, "summary").takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            list(card, "facts").forEach { Text("${str(it, "label")}: ${str(it, "value")}", style = MaterialTheme.typography.bodySmall) }
            Sources()
        } else {
            str(card, "summary").takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            Sources() // sources directly after the text they support
            list(card, "places").forEach { place ->
                Column(Modifier.padding(top = 4.dp)) {
                    Text("${(place.jsonObject["citation"]?.jsonPrimitive?.intOrNull ?: 0) + 1}. ${str(place, "name")}", style = MaterialTheme.typography.titleSmall)
                    listOf(str(place, "address"), if (place.jsonObject["openNow"]?.jsonPrimitive?.booleanOrNull == true) "Open now" else "", place.jsonObject["rating"]?.takeIf { it !is JsonNull }?.let { "${it.jsonPrimitive.content} ★" } ?: "").filter { it.isNotBlank() }.joinToString(" · ").takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = glass.muted) }
                    Row { MapsLink("Google Maps", str(place, "placeUrl").ifBlank { null }); MapsLink("Directions", str(place, "directionsUrl").ifBlank { null }); MapsLink("Reviews", str(place, "reviewsUrl").ifBlank { null }) }
                }
            }
        }
    }
}
@Composable fun MailListCard(data: JsonObject) {
    val glass = orbitGlassPalette()
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Untrusted content from your mail, shown as text.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (list(data, "threads").isEmpty()) Text("No matching email.")
        list(data, "threads").forEach { thread -> SelectionContainer { Column {
            Text((if (thread.jsonObject["unread"]?.jsonPrimitive?.booleanOrNull == true) "● " else "") + person(thread.jsonObject["from"]), style = MaterialTheme.typography.titleSmall)
            Text(str(thread, "subject"), style = MaterialTheme.typography.bodyMedium); Text(str(thread, "snippet") + "  " + str(thread, "date"), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        } } }
    }
}
@Composable fun MailThreadCard(data: JsonObject) {
    val glass = orbitGlassPalette()
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Untrusted content from your mail, shown as text.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        list(data, "messages").forEach { message -> SelectionContainer { Column {
            Text(person(message.jsonObject["from"]) + "  " + str(message, "date"), style = MaterialTheme.typography.titleSmall); Text(str(message, "subject"))
            DocOr(message.jsonObject["doc"], str(message, "text"))
            list(message, "attachments").takeIf { it.isNotEmpty() }?.let { Text("Attachments: ${it.joinToString { a -> a.jsonPrimitive.content }} (not opened)", style = MaterialTheme.typography.labelSmall, color = glass.muted) }
        } } }
        HybridSummary(list(data, "messages").joinToString("\n\n") { m -> "From ${person(m.jsonObject["from"])} on ${str(m, "date")}\nSubject: ${str(m, "subject")}\n${str(m, "text")}" })
    }
}
@Composable fun ChatMessagesCard(data: JsonObject) {
    val glass = orbitGlassPalette()
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Untrusted content from Google Chat, shown as text.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (list(data, "messages").isEmpty()) Text("No messages.")
        list(data, "messages").forEach { m -> SelectionContainer { Column { Text(str(m, "sender").ifBlank { "Someone" } + "  " + str(m, "time"), style = MaterialTheme.typography.titleSmall); DocOr(m.jsonObject["doc"], str(m, "text")) } } }
        HybridSummary(list(data, "messages").joinToString("\n") { m -> "${str(m, "sender").ifBlank { "Someone" }} (${str(m, "time")}): ${str(m, "text")}" })
    }
}
@Composable fun EmailReviewCard(row: JSONObject, store: WorkspaceStore) {
    val glass = orbitGlassPalette(); val context = LocalContext.current
    val action = Json.parseToJsonElement(row.toString()).jsonObject
    val preview = (action["preview"] as? JsonObject); val email = preview?.get("emailPreview") as? JsonObject
    var now by remember { mutableStateOf(System.currentTimeMillis() / 1000.0) }
    LaunchedEffect(row.optString("status")) { while (row.optString("status") == "sending_scheduled") { now = System.currentTimeMillis() / 1000.0; delay(250) } }
    val state = GoogleModel.emailReview(action, now); val flags = GoogleModel.firstTime(action)
    val draftOnly = row.optString("tool") == "create_draft" || str(preview, "sendMode") == "draft_only"
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        SelectionContainer { Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("Gmail · ${row.optString("label")} · ${row.optString("account")}", style = MaterialTheme.typography.labelSmall, color = glass.muted)
            Text("From: ${str(email, "from").ifBlank { row.optString("account") }}"); Text("To: ${str(email, "to")}")
            str(email, "cc").takeIf { it.isNotBlank() }?.let { Text("Cc: $it") }
            Text("Subject: ${str(email, "subject")}", style = MaterialTheme.typography.titleSmall)
            (str(email, "to").split(", ") + str(email, "cc").split(", ")).filter { it in flags }.forEach { Text("You haven’t emailed $it before.", color = glass.warm, style = MaterialTheme.typography.bodySmall) }
            Text(str(email, "body"), style = MaterialTheme.typography.bodyMedium)
        } }
        if (state.canSend) {
            Text("Nothing is ${if (draftOnly) "created" else "sent"} until you press ${if (draftOnly) "Create draft" else "Send"}. After Send you have 10 seconds to undo.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.action(row, "approve") }) { Text(if (draftOnly) "Create draft" else "Send") }; OrbitButton(enabled = !store.busy, onClick = { store.action(row, "cancel") }) { Text("Cancel") } }
            HybridRewrite(row, store)
        }
        if (row.optString("status") == "sending_scheduled") Row(Modifier.semantics { liveRegion = LiveRegionMode.Polite }, horizontalArrangement = Arrangement.spacedBy(8.dp)) { Text("Sending in ${state.undoLeft} s…"); OrbitButton(enabled = !store.busy && state.canUndo, onClick = { store.action(row, "cancel") }) { Text("Undo") } }
        if (state.message.isNotBlank()) Text(state.message, color = if (row.optString("status") in listOf("failed", "unknown")) MaterialTheme.colorScheme.error else glass.ink, style = MaterialTheme.typography.bodyMedium)
        state.openUrl?.let { url -> OrbitButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }) { Text("Open in Gmail ↗") } }
        if (state.canCheck) OrbitButton(enabled = !store.busy, onClick = { store.checkSend(row) }) { Text("Check Gmail") }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        Text("Dismissing this card does not cancel the email.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
    }
}
@Composable fun ChatReviewCard(row: JSONObject, store: WorkspaceStore) {
    val glass = orbitGlassPalette()
    val action = Json.parseToJsonElement(row.toString()).jsonObject; val chat = (action["preview"] as? JsonObject)?.get("chatPreview") as? JsonObject
    val status = row.optString("status"); val result = action["result"] as? JsonObject
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Google Chat · ${row.optString("label")} · ${row.optString("account")}", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        Text("Post to ${str(chat, "conversation").ifBlank { "a conversation" }}" + if (str(chat, "threadId").isNotBlank()) " in a thread" else "", style = MaterialTheme.typography.titleSmall)
        SelectionContainer { Text(str(chat, "text")) }
        if (status == "pending") { Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.action(row, "approve") }) { Text("Post") }; OrbitButton(enabled = !store.busy, onClick = { store.action(row, "cancel") }) { Text("Cancel") } }; HybridRewrite(row, store) }
        when (status) { "executing" -> Text("Posting…"); "succeeded" -> Text("Posted."); "failed" -> Text(str(result, "message").ifBlank { "This message wasn’t posted." }, color = MaterialTheme.colorScheme.error)
            "unknown" -> Text("Orbit isn’t sure this was posted. Check the conversation before trying again.", color = MaterialTheme.colorScheme.error); "confirmation_required" -> Text("Google needs an extra confirmation. Open the Google accounts card to answer it.") }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    }
}
@Composable fun ConversationDialog(record: SessionRecord, memory: MemoryStore? = null, onClose: () -> Unit) {
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    OrbitPanelDialog("Conversation", onClose, eyebrow = "This session", closeLabel = "Close") {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            OrbitHint(if (memory?.on == true) "Remembered across your devices for 24 hours, encrypted on Orbit’s server. Turn off in Settings → Memory." else "This session only, kept in memory. It is cleared when the conversation ends or you sign out.")
            if (memory?.notice?.isNotEmpty() == true) OrbitHint(memory.notice)
            if (memory?.on == true) OrbitButtonRow {
                OrbitButton(onClick = { scope.launch { runCatching { memory.forgetConversation() } } }, enabled = memory.recording) { Text("Don’t remember this") }
                OrbitButton(onClick = { scope.launch { runCatching { memory.startFresh() } } }) { Text("Start fresh") }
            }
            if (record.entries.isEmpty()) Text("Nothing said yet.")
            record.entries.forEach {
                if (it.role == "divider") { OrbitCardDivider(); OrbitHint(it.text) }
                else if (it.role == "orbit") Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text("Orbit" + (it.device?.let { device -> " · $device" } ?: ""), fontWeight = FontWeight.Bold, color = if (it.replayed) orbitGlassPalette().muted else orbitGlassPalette().ink)
                    LightText(it.text, ink = if (it.replayed) orbitGlassPalette().muted else orbitGlassPalette().ink, size = 14.sp)
                }
                else SelectionContainer { Text((if (it.role == "card") "Card shown: ${it.text}" else (if (it.role == "user") "You" else "Orbit") + (it.device?.let { device -> " · $device" } ?: "") + ": " + it.text), color = if (it.role == "card" || it.replayed) orbitGlassPalette().muted else orbitGlassPalette().ink) }
            }
        }
    }
}
@Composable fun AboutGoogleDialog(onClose: () -> Unit) { OrbitPanelDialog("About Google content", onClose, eyebrow = "Google Workspace", closeLabel = "Close") { Column(Modifier.orbitInset()) { Text(GoogleModel.aboutText) } } }
