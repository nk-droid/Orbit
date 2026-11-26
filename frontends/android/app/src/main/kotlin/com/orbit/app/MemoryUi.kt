package com.orbit.app
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*

/** The memory store and the two actions a card needs (continue goes through the voice session; review opens Settings). */
class MemoryUi(val store: MemoryStore, val onContinue: (Boolean) -> Unit, val onReview: () -> Unit)
val LocalMemory = staticCompositionLocalOf<MemoryUi?> { null }
private fun str(obj: JsonObject?, key: String) = (obj?.get(key) as? JsonPrimitive)?.takeIf { it.isString }?.content

/** The body of a memory card: offer, continue, saved, suggestion, learned or forgotten. Buttons call the store; the model has no path to them. */
@Composable fun MemoryCardBody(data: JsonObject) {
    val ui = LocalMemory.current ?: return
    val scope = rememberCoroutineScope()
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var undone by remember { mutableStateOf(setOf<String>()) }
    fun act(work: suspend () -> Unit) { busy = true; error = ""; scope.launch { try { work() } catch (failure: Exception) { error = Plain.of(failure, "That didn’t work.") } finally { busy = false } } }
    val key = str(data, "key").orEmpty()
    str(data, "resolved")?.let { Text(it); return }
    val memory = data["memory"] as? JsonObject
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        when {
            key == "offer" -> {
                Text("Orbit can remember your conversations for 24 hours so you can carry on from another device, keep facts you ask it to, and learn lasting facts about you from what you say.")
                Text("Stored encrypted on Orbit’s server and sent to Gemini through Firebase AI Logic at the start of each conversation. See, edit and delete everything in Settings → Memory.", style = MaterialTheme.typography.bodySmall)
                Row { OrbitButton(kind = OrbitButtonKind.Primary, onClick = { act { ui.store.configure(enabled = true, offered = true) } }, enabled = !busy, voiceLabel = "Turn on memory") { Text("Turn on memory") }; OrbitButton(onClick = { act { ui.store.configure(offered = true) } }, enabled = !busy, voiceLabel = "Not now") { Text("Not now") } }
            }
            key == "continue" -> {
                val conversation = data["conversation"] as? JsonObject
                Text(conversation?.let { MemoryModel.continuedLine(it).replace("Continued from", "Carry on the conversation from") + "?" } ?: "Carry on your last conversation?")
                ContinueTitle(str(conversation, "id"), ui.store)
                OfferCardCommand("continue") { ui.onContinue(true) }
                OfferCardCommand("startFresh") { ui.onContinue(false) }
                Row { OrbitButton(kind = OrbitButtonKind.Primary, onClick = { ui.onContinue(true) }, voiceLabel = "Continue") { Text("Continue") }; OrbitButton(onClick = { ui.onContinue(false) }, voiceLabel = "Start fresh") { Text("Start fresh") } }
            }
            key.startsWith("suggestion:") && memory != null -> {
                Text("“${str(memory, "text")}”"); Text("Nothing is saved until you answer. ${Confirmations.CARD_HINT}", style = MaterialTheme.typography.bodySmall)
                Row { OrbitButton(kind = OrbitButtonKind.Primary, onClick = { act { ui.store.confirm(str(memory, "id")!!) } }, enabled = !busy, voiceLabel = "Save") { Text("Save") }; OrbitButton(onClick = { act { ui.store.dismiss(str(memory, "id")!!) } }, enabled = !busy, voiceLabel = "Not now") { Text("Not now") } }
            }
            (key.startsWith("saved:") || key.startsWith("forgot:")) && memory != null -> {
                Text("“${str(memory, "text")}”"); Text(if (key.startsWith("saved:")) "Saved to memory on all your devices." else "Removed from memory on all your devices.", style = MaterialTheme.typography.bodySmall)
                OrbitButton(onClick = { act { ui.store.undo(str(memory, "id")!!, key) } }, enabled = !busy, voiceLabel = "Undo") { Text("Undo") }
            }
            key == "learned" -> {
                (data["items"] as? JsonArray).orEmpty().map { it.jsonObject }.forEach { item ->
                    val id = str(item, "id")!!
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(str(item, "text").orEmpty(), Modifier.weight(1f), fontStyle = if (id in undone) FontStyle.Italic else null)
                        if (id !in undone) OrbitButton(onClick = { act { ui.store.undo(id); undone = undone + id } }, enabled = !busy, voiceLabel = "Undo") { Text("Undo") }
                    }
                }
                Text("Learned from what you said. Health, money, beliefs, credentials and exact addresses are never learned.", style = MaterialTheme.typography.bodySmall)
                OrbitButton(onClick = ui.onReview, voiceLabel = "Review") { Text("Review") }
            }
        }
        if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
    }
}

/** Settings → Memory: the two switches, everything remembered, and deletion. */
@Composable fun MemorySettingsSection(store: MemoryStore, initialFilter: String = "") {
    val scope = rememberCoroutineScope()
    var filter by remember { mutableStateOf(initialFilter) }
    var query by remember { mutableStateOf("") }
    var adding by remember { mutableStateOf("") }
    var editing by remember { mutableStateOf<Pair<String, String>?>(null) }
    var confirm by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    fun run(work: suspend () -> Unit) { error = ""; scope.launch { try { work() } catch (failure: Exception) { error = Plain.of(failure, "That didn’t work.") } } }
    LaunchedEffect(store.enabled, filter) { if (store.enabled) runCatching { store.refresh(query, filter) } }
    if (!store.loaded) { Text("Loading memory settings…"); return }
    if (!store.available) { OrbitHint("Memory isn’t set up on this Orbit server yet. It needs an encryption key (ORBIT_DATA_KEY)."); return }
    val glass = orbitGlassPalette()
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        OrbitSwitchRow("Remember conversations and facts across my devices", store.enabled, { on -> run { store.configure(enabled = on, offered = true) } })
        if (store.enabled) OrbitSwitchRow("Learn from conversations", store.learn, { on -> run { store.configure(learn = on) } })
        OrbitHint("Conversations are kept 24 hours so you can continue on another device; facts stay until you delete them. Stored encrypted on Orbit’s server and sent to Gemini through Firebase AI Logic at the start of each conversation. With learning on, what you said is sent to Gemini once more afterwards to find lasting facts. Health, money, beliefs, credentials and exact addresses are never learned automatically.")
        if (!store.enabled) OrbitHint("Memory is off. Anything already saved stays until you delete it.")
        if (store.enabled) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OrbitTextField(query, { query = it }, Modifier.weight(1f), label = { Text("Search memories") }, singleLine = true)
                OrbitButton(onClick = { run { store.refresh(query, filter) } }, voiceLabel = "Search") { Text("Search") }
            }
            OrbitButtonRow { listOf("" to "All", "learned" to "Learned", "suggested" to "Suggestions").forEach { (value, label) -> OrbitButton(kind = if (filter == value) OrbitButtonKind.Secondary else OrbitButtonKind.Quiet, onClick = { filter = value }, voiceLabel = label) { Text(label) } } }
            if (store.items.isEmpty()) OrbitHint("Nothing remembered yet.")
            store.items.forEach { item ->
                val id = str(item, "id")!!; val suggested = str(item, "status") == "suggested"
                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(Color.White.copy(alpha = 0.03f)).border(1.dp, Color.White.copy(alpha = 0.06f), RoundedCornerShape(10.dp)).padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    if (editing?.first == id) {
                        OrbitTextField(editing!!.second, { editing = id to TextRules.take(it, 300) }, Modifier.fillMaxWidth(), label = { Text("Memory") })
                        OrbitButtonRow { OrbitButton(kind = OrbitButtonKind.Primary, onClick = { run { store.edit(id, text = editing!!.second); editing = null } }, voiceLabel = "Save") { Text("Save") }; OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { editing = null }, voiceLabel = "Cancel") { Text("Cancel") } }
                    } else Text((if (item["pinned"]?.jsonPrimitive?.boolean == true) "📌 " else "") + str(item, "text").orEmpty())
                    val source = item["source"] as? JsonObject
                    OrbitHint((if (suggested) "Suggested · not saved yet" else str(item, "label").orEmpty()) + (if (str(source, "by") == "learned") str(source, "inference")?.let { " " + HybridTaskModel.label(it).lowercase() } ?: "" else "") + (str(source, "deviceName")?.let { " · from $it" } ?: "") + " · " + str(item, "createdAt").orEmpty().take(10))
                    OrbitButtonRow {
                        if (suggested) { OrbitButton(kind = OrbitButtonKind.Primary, onClick = { run { store.confirm(id) } }, voiceLabel = "Save") { Text("Save") }; OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { run { store.dismiss(id) } }, voiceLabel = "Not now") { Text("Not now") } }
                        else {
                            OrbitButton(onClick = { editing = id to str(item, "text").orEmpty() }, voiceLabel = "Edit") { Text("Edit") }
                            OrbitButton(onClick = { run { store.edit(id, pinned = item["pinned"]?.jsonPrimitive?.boolean != true) } }, voiceLabel = if (item["pinned"]?.jsonPrimitive?.boolean == true) "Unpin" else "Pin") { Text(if (item["pinned"]?.jsonPrimitive?.boolean == true) "Unpin" else "Pin") }
                            OrbitButton(kind = OrbitButtonKind.Destructive, onClick = { run { store.remove(id) } }, voiceLabel = "Delete") { Text("Delete") }
                        }
                    }
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OrbitTextField(adding, { adding = TextRules.take(it, 300) }, Modifier.weight(1f), label = { Text("Add something to remember") }, singleLine = true)
                OrbitButton(onClick = { if (adding.isNotBlank()) run { store.add(adding.trim()); adding = "" } }, voiceLabel = "Add") { Text("Add") }
            }
        }
        OrbitButtonRow {
            var deleteMenu by remember { mutableStateOf(false) }
            if (confirm == "memories") { OrbitButton(kind = OrbitButtonKind.Destructive, onClick = { run { store.removeAll(); confirm = "" } }, voiceLabel = "Delete all memories") { Text("Delete all memories") }; OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { confirm = "" }, voiceLabel = "Keep them") { Text("Keep them") } }
            else if (confirm == "conversations") { OrbitButton(kind = OrbitButtonKind.Destructive, onClick = { run { store.forgetAllConversations(); confirm = "" } }, voiceLabel = "Delete conversation history") { Text("Delete conversation history") }; OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { confirm = "" }, voiceLabel = "Keep it") { Text("Keep it") } }
            else Box {
                OrbitButton(kind = OrbitButtonKind.Destructive, onClick = { deleteMenu = true }, voiceLabel = null) { Text("Delete…") }
                DropdownMenu(deleteMenu, { deleteMenu = false }) {
                    DropdownMenuItem(text = { Text("Delete all memories…") }, onClick = { deleteMenu = false; confirm = "memories" })
                    DropdownMenuItem(text = { Text("Delete conversation history…") }, onClick = { deleteMenu = false; confirm = "conversations" })
                }
            }
        }
        if (error.isNotEmpty()) OrbitHint(error, error = true)
    }
}
