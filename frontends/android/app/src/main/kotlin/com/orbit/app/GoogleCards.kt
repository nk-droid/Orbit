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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.clickable
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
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
private fun openMapsUrl(context: android.content.Context, safe: String) = context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
/** A round 44 dp icon action that opens a vetted Maps link (ACTION_VIEW without a package, after the host check, so the Maps app or the browser answers). Hidden when the URL is missing or rejected. */
@Composable private fun MapsIconLink(glyph: String, description: String, url: String?) {
    val context = LocalContext.current; val safe = GoogleModel.mapsUrl(url) ?: return
    OrbitIconButton(onClick = { openMapsUrl(context, safe) }, description = description, size = 44.dp, modifier = Modifier.semantics { contentDescription = description }) { MapsGlyph(glyph, orbitGlassPalette().accent) }
}
/** Footer of every Maps card: hairline, "From Google Maps" with an About button, then source titles as small wrapping text links. */
@OptIn(ExperimentalLayoutApi::class)
@Composable fun MapsCardFooter(card: JsonObject, onSources: () -> Unit) = MapsFooter(list(card, "sources").map { it.jsonObject }, onSources)
@OptIn(ExperimentalLayoutApi::class)
@Composable private fun MapsFooter(sources: List<JsonObject>, onSources: () -> Unit) {
    val glass = orbitGlassPalette(); val context = LocalContext.current
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 4.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            MapsGlyph("pin", glass.muted, 14.dp); Spacer(Modifier.width(6.dp))
            Text(GoogleModel.sourceLabel, Modifier.weight(1f), style = MaterialTheme.typography.labelSmall, color = glass.muted)
            OrbitIconButton(onClick = onSources, description = "About Google content", size = 44.dp, modifier = Modifier.semantics { contentDescription = "About Google content" }) { MapsGlyph("info", glass.muted, 18.dp) }
        }
        if (sources.isNotEmpty()) FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            sources.forEach { source ->
                val title = GoogleModel.shortSourceTitle(str(source, "title").ifBlank { "Source" }); val safe = GoogleModel.mapsUrl(str(source, "url").ifBlank { null })
                if (safe == null) Text(title, style = MaterialTheme.typography.labelSmall, color = glass.muted, maxLines = 2)
                else Text(title, Modifier.clickable(role = Role.Button, onClickLabel = "Open $title") { openMapsUrl(context, safe) }.padding(vertical = 4.dp), style = MaterialTheme.typography.labelSmall.copy(textDecoration = TextDecoration.Underline), color = glass.accent, maxLines = 2)
            }
        }
    }
}
@Composable fun MapsResultCard(card: JsonObject) {
    val glass = orbitGlassPalette(); val kind = str(card, "kind")
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (kind == "route") {
            val mode = str(card, "mode").ifBlank { "DRIVE" }.uppercase()
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                MapsGlyph(mapsModeGlyph(mode), glass.accent, 28.dp)
                Column(Modifier.weight(1f)) {
                    Text(str(card, "duration").ifBlank { "No route found" }, style = MaterialTheme.typography.titleMedium.copy(fontSize = 20.sp), maxLines = 2)
                    Text(listOf(str(card, "distance"), mode.lowercase(), if (card["trafficAware"]?.jsonPrimitive?.booleanOrNull == true) "live traffic" else "").filter { it.isNotBlank() }.joinToString(" · "), style = MaterialTheme.typography.labelMedium, color = glass.muted, maxLines = 2)
                }
                MapsIconLink("directions", "Open directions in Google Maps", str(card, "openUrl").ifBlank { null })
            }
            Text("Distance and time only. Open Google Maps for directions.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        } else if (kind == "weather") {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                MapsGlyph(mapsConditionGlyph(GoogleModel.conditionGroup(str(card, "condition").ifBlank { null })), glass.accent, 26.dp)
                Text(str(card, "summary"), Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge.copy(fontSize = 15.sp))
            }
            list(card, "facts").filter { str(it, "icon") != "condition" }.forEach { fact ->
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.width(18.dp), contentAlignment = Alignment.TopCenter) { MapsGlyph(mapsFactGlyph(str(fact, "icon").ifBlank { null }), glass.accent, 18.dp) }
                    Text(str(fact, "label"), Modifier.weight(1f), style = MaterialTheme.typography.labelMedium, color = glass.muted)
                    Text(str(fact, "value"), Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, textAlign = TextAlign.End)
                }
            }
        } else {
            str(card, "summary").takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            list(card, "places").forEach { place ->
                val name = str(place, "name"); val detour = (place as? JsonObject)?.get("detour") as? JsonObject
                val facts = listOf(str(place, "address"),
                    (place as? JsonObject)?.get("openNow")?.jsonPrimitive?.booleanOrNull?.let { if (it) "Open now" else "Closed now" } ?: "",
                    place.jsonObject["rating"]?.takeIf { it !is JsonNull }?.let { "${it.jsonPrimitive.content} ★" } ?: "",
                    str(detour, "duration").let { d -> if (d.isBlank()) "" else "adds $d" + str(detour, "distance").let { x -> if (x.isBlank()) "" else " ($x)" } }).filter { it.isNotBlank() }
                HorizontalDivider(color = glass.muted.copy(alpha = 0.25f))
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("${(place.jsonObject["citation"]?.jsonPrimitive?.intOrNull ?: 0) + 1}. $name", style = MaterialTheme.typography.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        if (facts.isNotEmpty()) Text(facts.joinToString(" · "), style = MaterialTheme.typography.labelSmall, color = glass.muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                    MapsIconLink("map", "Open $name in Google Maps", str(place, "placeUrl").ifBlank { null })
                    MapsIconLink("directions", "Directions to $name", str(place, "directionsUrl").ifBlank { null })
                    MapsIconLink("star", "Reviews of $name", str(place, "reviewsUrl").ifBlank { null })
                }
            }
        }
    }
}
@Composable fun MailListCard(data: JsonObject) {
    val glass = orbitGlassPalette()
    val openFile = remember { mutableStateOf<Pair<String, GoogleModel.FilePreview?>?>(null) }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Untrusted content from your mail, shown as text.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (list(data, "threads").isEmpty()) Text(GoogleModel.emptyText(data, "No matching emails."))
        list(data, "threads").forEach { thread -> SelectionContainer { Column {
            Text((if (thread.jsonObject["unread"]?.jsonPrimitive?.booleanOrNull == true) "● " else "") + person(thread.jsonObject["from"]), style = MaterialTheme.typography.titleSmall)
            Text(str(thread, "subject"), style = MaterialTheme.typography.bodyMedium); Text(str(thread, "snippet") + "  " + str(thread, "date"), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        } } }
    }
}
@Composable fun MailThreadCard(data: JsonObject) {
    val glass = orbitGlassPalette()
    val openFile = remember { mutableStateOf<Pair<String, GoogleModel.FilePreview?>?>(null) }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Untrusted content from your mail, shown as text.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        list(data, "messages").forEach { message -> SelectionContainer { Column {
            Text(person(message.jsonObject["from"]) + "  " + str(message, "date"), style = MaterialTheme.typography.titleSmall); Text(str(message, "subject"))
            DocOr(message.jsonObject["doc"], str(message, "text"))
            list(message, "attachments").takeIf { it.isNotEmpty() && GoogleModel.mailFiles(message).isEmpty() }?.let { Text("Attachments: ${it.joinToString { a -> a.jsonPrimitive.content }} (not opened)", style = MaterialTheme.typography.labelSmall, color = glass.muted) }
            GoogleModel.mailFiles(message).takeIf { it.isNotEmpty() }?.let { MailFileChips(it, str(data, "connectionId"), openFile) }
        } } }
        HybridSummary(list(data, "messages").joinToString("\n\n") { m -> "From ${person(m.jsonObject["from"])} on ${str(m, "date")}\nSubject: ${str(m, "subject")}\n${str(m, "text")}" })
    }
}
@Composable fun ChatMessagesCard(data: JsonObject) {
    val glass = orbitGlassPalette()
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Untrusted content from Google Chat, shown as text.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (list(data, "messages").isEmpty()) Text(GoogleModel.emptyText(data, "No messages."))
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
            Text("Nothing is ${if (draftOnly) "created" else "sent"} until you press ${if (draftOnly) "Create draft" else "Send"}. After Send you have 10 seconds to undo. ${Confirmations.CARD_HINT}", style = MaterialTheme.typography.labelSmall, color = glass.muted)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.action(row, "approve") }, voiceLabel = if (draftOnly) "Create draft" else "Send") { Text(if (draftOnly) "Create draft" else "Send") }; OrbitButton(enabled = !store.busy, onClick = { store.action(row, "cancel") }, voiceLabel = "Cancel") { Text("Cancel") } }
            HybridRewrite(row, store)
        }
        if (row.optString("status") == "sending_scheduled") Row(Modifier.semantics { liveRegion = LiveRegionMode.Polite }, horizontalArrangement = Arrangement.spacedBy(8.dp)) { Text("Sending in ${state.undoLeft} s…"); OrbitButton(enabled = !store.busy && state.canUndo, onClick = { store.action(row, "cancel") }, voiceLabel = "Undo") { Text("Undo") } }
        if (state.message.isNotBlank()) Text(state.message, color = if (row.optString("status") in listOf("failed", "unknown")) MaterialTheme.colorScheme.error else glass.ink, style = MaterialTheme.typography.bodyMedium)
        state.openUrl?.let { url -> OrbitButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, voiceLabel = "Open in Gmail ↗") { Text("Open in Gmail ↗") } }
        if (state.canCheck) OrbitButton(enabled = !store.busy, onClick = { store.checkSend(row) }, voiceLabel = "Check Gmail") { Text("Check Gmail") }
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
        if (status == "pending") { Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.action(row, "approve") }, voiceLabel = "Post") { Text("Post") }; OrbitButton(enabled = !store.busy, onClick = { store.action(row, "cancel") }, voiceLabel = "Cancel") { Text("Cancel") } }; HybridRewrite(row, store) }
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
                OrbitButton(onClick = { scope.launch { runCatching { memory.forgetConversation() } } }, enabled = memory.recording, voiceLabel = "Don’t remember this") { Text("Don’t remember this") }
                OrbitButton(onClick = { scope.launch { runCatching { memory.startFresh() } } }, voiceLabel = "Start fresh") { Text("Start fresh") }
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
