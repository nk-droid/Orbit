package com.orbit.app

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.google.firebase.ai.type.Schema
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*
import org.json.JSONObject

/** "On this device" or "In the cloud", shown with every hybrid result. */
@Composable fun HybridSourceBadge(source: String) {
    AssistChip(onClick = {}, enabled = false, label = { Text(HybridTaskModel.label(source), style = MaterialTheme.typography.labelSmall) })
}

/** Summarize on a mail thread or Chat messages card. Shown here only: never sent to the conversation, stored or synced. */
@Composable fun HybridSummary(text: String) {
    if (text.isBlank()) return
    val glass = orbitGlassPalette(); val scope = rememberCoroutineScope()
    var busy by remember(text) { mutableStateOf(false) }; var summary by remember(text) { mutableStateOf<String?>(null) }
    var source by remember(text) { mutableStateOf("") }; var error by remember(text) { mutableStateOf("") }
    fun summarize() { busy = true; error = ""; scope.launch {
        try { val result = HybridTask.run("card_summary", HybridTaskModel.framed(text)); summary = result.value.jsonPrimitive.content; source = result.source }
        catch (failure: Exception) { error = Plain.of(failure, "That didn’t work.") } finally { busy = false } } }
    OfferCardCommand("summarize", enabled = summary == null && !busy) { summarize() }
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        summary?.let { Text(it, style = MaterialTheme.typography.bodyMedium); Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) { Text("Summary · may miss details  ", style = MaterialTheme.typography.labelSmall, color = glass.muted); HybridSourceBadge(source) } }
            ?: OrbitIconButton(enabled = !busy, onClick = { summarize() }, description = "Summarize", size = 36.dp,
                modifier = Modifier.semantics { contentDescription = "Summarize" }) { Text(if (busy) "…" else "✦", fontSize = 16.sp) }
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    }
}

/** Shorter and Friendlier on a pending email or Chat review. The rewrite becomes a new review that still needs Send or Post. */
@Composable fun HybridRewrite(row: JSONObject, store: WorkspaceStore) {
    val target = remember(row.toString()) { GoogleModel.rewriteTarget(Json.parseToJsonElement(row.toString()).jsonObject) } ?: return
    if (row.optString("status") != "pending") return
    val glass = orbitGlassPalette(); val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf("") }; var error by remember { mutableStateOf("") }
    fun rewrite(style: String) { busy = style; error = ""; scope.launch {
        try {
            val task = HybridTaskModel.task("draft_rewrite")!!
            val instruction = "${(task["styles"] as JsonObject)[style]!!.jsonPrimitive.content} ${task["instruction"]!!.jsonPrimitive.content}"
            val result = HybridTask.run("draft_rewrite", HybridTaskModel.framed(target.text), instruction = instruction)
            store.rewrite(row, result.value.jsonPrimitive.content)
        } catch (failure: Exception) { error = Plain.of(failure, "That didn’t work.") } finally { busy = "" } } }
    OfferCardCommand("shorter", enabled = busy.isEmpty() && !store.busy) { rewrite("shorter") }
    OfferCardCommand("friendlier", enabled = busy.isEmpty() && !store.busy) { rewrite("friendlier") }
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        var open by remember { mutableStateOf(false) }
        Box {
            OrbitButton(enabled = busy.isEmpty() && !store.busy, onClick = { open = true }, voiceLabel = if (busy.isNotEmpty()) "Rewriting…" else "Rewrite ▾") { Text(if (busy.isNotEmpty()) "Rewriting…" else "Rewrite ▾") }
            VoiceControlEntry("Shorter", busy.isEmpty() && !store.busy) { open = false; rewrite("shorter") }
            VoiceControlEntry("Friendlier", busy.isEmpty() && !store.busy) { open = false; rewrite("friendlier") }
            DropdownMenu(open, { open = false }) {
                DropdownMenuItem(text = { Text("Shorter") }, onClick = { open = false; rewrite("shorter") })
                DropdownMenuItem(text = { Text("Friendlier") }, onClick = { open = false; rewrite("friendlier") })
            }
        }
        Text("Rewriting makes a new draft for you to review. Nothing is sent until you approve it.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    }
}

/** A short title for the continue card from the conversation's last turns. On failure the card keeps its default text. */
@Composable fun ContinueTitle(conversationId: String?, store: MemoryStore) {
    var title by remember(conversationId) { mutableStateOf<Pair<String, String>?>(null) }
    LaunchedEffect(conversationId) {
        if (conversationId == null) return@LaunchedEffect
        val turns = store.peek(conversationId).takeIf { it.isNotEmpty() } ?: return@LaunchedEffect
        val text = turns.joinToString("\n") { "${if ((it["role"] as? JsonPrimitive)?.content == "user") "User" else "Orbit"}: ${(it["text"] as? JsonPrimitive)?.content.orEmpty()}" }
        runCatching { HybridTask.run("continue_title", HybridTaskModel.framed(text)) }.getOrNull()?.let { title = it.value.jsonPrimitive.content to it.source }
    }
    title?.let { (text, source) -> Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) { Text("“$text”  ", style = MaterialTheme.typography.bodySmall); HybridSourceBadge(source) } }
}

/** A suggested name and description for a saved-workflow draft, from its step metadata. The user edits before applying. */
@Composable fun WorkflowNameSuggestion(steps: List<String>, busy: Boolean, apply: (String, String) -> Unit) {
    if (steps.isEmpty()) return
    val glass = orbitGlassPalette(); val scope = rememberCoroutineScope()
    var working by remember { mutableStateOf(false) }; var error by remember { mutableStateOf("") }
    var name by remember { mutableStateOf<String?>(null) }; var description by remember { mutableStateOf("") }; var source by remember { mutableStateOf("") }
    if (name == null) {
        OrbitButton(enabled = !working, onClick = { working = true; error = ""; scope.launch {
            try {
                val schema = Schema.obj(mapOf("name" to Schema.string(), "description" to Schema.string()))
                val result = HybridTask.run("workflow_title", HybridTaskModel.framed(steps.mapIndexed { index, step -> "${index + 1}. $step" }.joinToString("\n")), schema = schema,
                    validate = { (it.jsonObject["name"] as? JsonPrimitive)?.content?.isNotBlank() == true })
                name = result.value.jsonObject["name"]!!.jsonPrimitive.content.let { TextRules.take(it, 40) }; description = (result.value.jsonObject["description"] as? JsonPrimitive)?.content.orEmpty().let { TextRules.take(it, 140) }; source = result.source
            } catch (failure: Exception) { error = Plain.of(failure, "That didn’t work.") } finally { working = false } } }, voiceLabel = if (working) "Suggesting…" else "Suggest a name") { Text(if (working) "Suggesting…" else "Suggest a name") }
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        return
    }
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        OrbitTextField(name!!, { name = TextRules.take(it, 40) }, label = { Text("Name") }, singleLine = true)
        OrbitTextField(description, { description = TextRules.take(it, 140) }, label = { Text("Description") })
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) { Text("Suggested · edit before using it  ", style = MaterialTheme.typography.labelSmall, color = glass.muted); HybridSourceBadge(source) }
        Row { OrbitButton(enabled = !busy && name!!.isNotBlank(), onClick = { apply(name!!.trim(), description.trim()) }, voiceLabel = "Use this name") { Text("Use this name") }; OrbitButton(onClick = { name = null }, voiceLabel = "Dismiss") { Text("Dismiss") } }
    }
}
