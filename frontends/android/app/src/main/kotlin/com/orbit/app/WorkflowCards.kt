package com.orbit.app

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.*

/** Review a draft: every capability, site and approval mark is listed before Save. Only this card can save. */
@Composable
fun WorkflowDraftCard(store: WorkflowStore, draftId: String) {
    val glass = orbitGlassPalette()
    val draft = store.drafts[draftId]
    if (draft == null && draftId in store.saved) { Text("Saved. Say “run ${store.saved[draftId]}” to use it.", style = MaterialTheme.typography.bodySmall, color = glass.muted); return }
    if (draft == null) { Text("This draft is no longer open.", style = MaterialTheme.typography.bodySmall, color = glass.muted); return }
    val definition = draft.getValue("definition").jsonObject
    val scope = definition.getValue("scope").jsonObject
    fun list(key: String) = (scope[key] as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList()
    val effects = (draft["effects"] as? JsonArray)?.associate { val row = it.jsonObject; WorkflowModel.text(row, "id") to WorkflowModel.text(row, "effect") } ?: emptyMap()
    val privateSet = (draft["private"] as? JsonArray)?.associate { val row = it.jsonObject; WorkflowModel.text(row, "name") to ((row["set"] as? JsonPrimitive)?.booleanOrNull == true) } ?: emptyMap()
    var values by remember(draftId) { mutableStateOf(mapOf<String, String>()) }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Uses ${list("capabilities").joinToString(", ").ifBlank { "nothing yet" }}" + (list("sites").takeIf { it.isNotEmpty() }?.let { ", sites: ${it.joinToString(", ")}" } ?: "") + (list("connections").takeIf { it.isNotEmpty() }?.let { ", Google accounts: ${it.size}" } ?: ""), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        WorkflowNameSuggestion(WorkflowModel.steps(definition["steps"] as? JsonArray).map { WorkflowModel.describeStep(it) }, store.busy) { name, description ->
            store.editDraft(draftId, buildJsonArray { add(buildJsonObject { put("op", "set_meta"); put("name", name); put("description", description) }) })
        }
        WorkflowModel.steps(definition["steps"] as? JsonArray).forEach { step ->
            val id = WorkflowModel.text(step, "id"); val effect = effects[id]
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(WorkflowModel.describeStep(step) + (effect?.let { ", ${WorkflowModel.effectLabels[it] ?: it}" } ?: ""), Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = if (effect == "consequential") glass.warm else glass.ink)
                if (effect == "consequential" && WorkflowModel.text(step, "kind") == "step") OrbitButton(enabled = !store.busy, onClick = { store.editDraft(draftId, buildJsonArray { addJsonObject { put("op", "unmark_consequential"); put("stepId", id) } }) }, voiceLabel = "Don’t ask each time") { Text("Don’t ask each time") }
            }
        }
        (definition["parameters"] as? JsonArray)?.map { it.jsonObject }?.forEach { param ->
            val name = WorkflowModel.text(param, "name") ?: return@forEach; val label = WorkflowModel.text(param, "label") ?: name
            val private = WorkflowModel.text(param, "kind") == "private"
            Text("$label, " + when { private -> if (privateSet[name] == true) "private, saved encrypted" else "private, asked each run"; WorkflowModel.text(param, "type") == "document" -> if (WorkflowModel.text(param, "default") != null) "stored file chosen" else "choose a file on the web app"; else -> WorkflowModel.text(param, "default")?.takeIf { it.isNotEmpty() }?.let { "default “$it”" } ?: "asked each run" }, style = MaterialTheme.typography.labelSmall, color = glass.muted)
            if (private) Row(verticalAlignment = Alignment.CenterVertically) {
                OrbitTextField(values[name] ?: "", { values = values + (name to it) }, Modifier.weight(1f).semantics { contentDescription = "Private value for $label" }, singleLine = true, visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
                OrbitButton(enabled = !store.busy && !values[name].isNullOrEmpty(), onClick = { store.editDraft(draftId, buildJsonArray { addJsonObject { put("op", "set_private_value"); put("param", name); put("value", values[name]) } }); values = values - name }, voiceLabel = "Keep") { Text("Keep") }
            }
        }
        if ((draft["privateStorage"] as? JsonPrimitive)?.booleanOrNull == false && privateSet.isNotEmpty()) Text("This Orbit server has no data key, so private values are asked for on every run and never stored.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        val errors = (draft["errors"] as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList()
        errors.forEach { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        if (errors.isEmpty()) Text(Confirmations.CARD_HINT, style = MaterialTheme.typography.labelSmall)
        Row {
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy && errors.isEmpty(), onClick = { store.saveDraft(draftId) }, voiceLabel = "Save workflow") { Text("Save workflow") }
            Spacer(Modifier.width(8.dp))
            OrbitButton(enabled = !store.busy, onClick = { store.discardDraft(draftId) }, voiceLabel = "Discard") { Text("Discard") }
        }
    }
}

@Composable
fun WorkflowRunCard(store: WorkflowStore, runId: String) {
    val glass = orbitGlassPalette()
    val run = store.runs[runId]
    if (run == null) { Text("This run isn’t loaded.", style = MaterialTheme.typography.bodySmall, color = glass.muted); return }
    val status = WorkflowModel.text(run, "status")
    val waiting = WorkflowModel.waiting(run)
    var values by remember(runId) { mutableStateOf(mapOf<String, String>()) }
    var picked by remember(runId, WorkflowModel.text(waiting, "path")) { mutableStateOf(setOf<Int>()) }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("${WorkflowModel.label(status)}, version ${WorkflowModel.text(run, "version")}" + (WorkflowModel.text(run, "reason")?.let { ", $it" } ?: ""), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        (run["private"] as? JsonArray)?.takeIf { it.isNotEmpty() }?.let { rows -> Text("Private values: " + rows.joinToString(", ") { val row = it.jsonObject; "${WorkflowModel.text(row, "label")} ${if ((row["set"] as? JsonPrimitive)?.booleanOrNull == true) "✓" else "—"}" }, style = MaterialTheme.typography.labelSmall, color = glass.muted) }
        when {
            status == "paused" -> OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.resume(runId) }, voiceLabel = "Continue") { Text("Continue") }
            waiting == null -> {}
            WorkflowModel.text(waiting, "status") == "waiting_assistant" -> Text("Orbit is working on: ${WorkflowModel.text(waiting, "instruction")}", style = MaterialTheme.typography.bodySmall)
            WorkflowModel.text(waiting, "status") == "waiting_device" -> Text("Waiting for this device to open Chrome. Tap the Open Chrome notification if it asks.", style = MaterialTheme.typography.bodySmall)
            WorkflowModel.text(waiting, "status") == "waiting_approval" -> {
                val review = store.reviews[runId]
                if (review == null) Text("Loading what needs your approval…", style = MaterialTheme.typography.bodySmall, color = glass.muted)
                else Column(Modifier.semantics { contentDescription = "Workflow step awaiting approval" }, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    review.second.forEach { action -> Text(BrowserSessionModel.describe(action) + ", on ${BrowserSessionModel.text(action, "origin") ?: BrowserSessionModel.text(action, "url")}", style = MaterialTheme.typography.titleSmall) }
                    Row {
                        OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.approve(runId) }, voiceLabel = if (review.first != null) "Approve all" else "Approve") { Text(if (review.first != null) "Approve all" else "Approve") }
                        Spacer(Modifier.width(8.dp))
                        OrbitButton(enabled = !store.busy, onClick = { store.reject(runId) }, voiceLabel = "Reject") { Text("Reject") }
                    }
                }
            }
            WorkflowModel.text(waiting, "reason") in listOf("values", "ask") -> {
                val fields = if (WorkflowModel.text(waiting, "reason") == "values") (waiting["missing"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
                    else listOf(buildJsonObject { put("name", WorkflowModel.text(waiting, "param")); put("label", WorkflowModel.text(waiting, "label")); put("kind", WorkflowModel.text(waiting, "paramKind")); put("type", WorkflowModel.text(waiting, "paramType")) })
                fields.forEach { field ->
                    val name = WorkflowModel.text(field, "name") ?: return@forEach; val private = WorkflowModel.text(field, "kind") == "private"
                    OrbitTextField(values[name] ?: "", { values = values + (name to it) }, Modifier.fillMaxWidth(), label = { Text((WorkflowModel.text(field, "label") ?: name) + if (private) " (private)" else "") }, singleLine = true,
                        visualTransformation = if (private) PasswordVisualTransformation() else androidx.compose.ui.text.input.VisualTransformation.None)
                }
                OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy && fields.all { !values[WorkflowModel.text(it, "name")].isNullOrEmpty() }, onClick = { store.values(runId, values); values = emptyMap() }, voiceLabel = "Continue") { Text("Continue") }
            }
            WorkflowModel.text(waiting, "reason") == "choose" -> {
                val items = (waiting["items"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
                val handled = (waiting["handled"] as? JsonObject)?.keys ?: emptySet()
                Text(WorkflowModel.text(waiting, "title") ?: "Choose", style = MaterialTheme.typography.titleSmall)
                items.forEachIndexed { index, item ->
                    val label = WorkflowModel.text(item, "title") ?: WorkflowModel.text(item, "name") ?: WorkflowModel.text(item, "url") ?: item.values.firstOrNull()?.toString() ?: ""
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        OrbitCheckbox(index in picked, { picked = if (index in picked) picked - index else picked + index }, enabled = "$index" !in handled, modifier = Modifier.semantics { contentDescription = label })
                        Text(label + if ("$index" in handled) ", already handled" else "", style = MaterialTheme.typography.bodySmall)
                    }
                }
                val min = (waiting["min"] as? JsonPrimitive)?.intOrNull ?: 0; val max = (waiting["max"] as? JsonPrimitive)?.intOrNull ?: items.size
                OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy && picked.size in min..max, onClick = { store.choose(runId, WorkflowModel.text(waiting, "path")!!, picked.sorted()) }, voiceLabel = "Continue with ${picked.size}") { Text("Continue with ${picked.size}") }
            }
            WorkflowModel.text(waiting, "reason") == "needs_guidance" -> Text("Orbit couldn’t find exactly one ${WorkflowModel.text(waiting, "role")} named “${WorkflowModel.text(waiting, "name")}” (${WorkflowModel.text(waiting, "candidates")} found). Tell Orbit which one to use, or skip.", style = MaterialTheme.typography.bodySmall)
        }
        (run["steps"] as? JsonArray)?.takeIf { it.isNotEmpty() }?.let { steps -> Text("Steps: " + steps.joinToString(", ") { val row = it.jsonObject; "${WorkflowModel.text(row, "path")} ${WorkflowModel.text(row, "status")}" }, style = MaterialTheme.typography.labelSmall, color = glass.muted) }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        if (status !in listOf("completed", "failed", "cancelled")) Row {
            if (WorkflowModel.text(waiting, "path")?.contains("[") == true) OrbitButton(enabled = !store.busy, onClick = { store.skipItem(runId) }, voiceLabel = "Skip this item") { Text("Skip this item") }
            OrbitButton(enabled = !store.busy, onClick = { store.cancel(runId) }, voiceLabel = "Cancel run") { Text("Cancel run") }
        }
    }
}

@Composable
fun WorkflowListCard(store: WorkflowStore) {
    val glass = orbitGlassPalette()
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (store.workflows.isEmpty()) Text("No saved workflows yet. Do a task once, then ask Orbit to save it as a workflow.", style = MaterialTheme.typography.bodySmall, color = glass.muted)
        store.workflows.forEach { row ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${WorkflowModel.text(row, "name")}, v${WorkflowModel.text(row, "version")}" + ((row["lastRun"] as? JsonObject)?.let { ", last run ${WorkflowModel.label(WorkflowModel.text(it, "status"))}" } ?: ""), Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                OrbitButton(enabled = !store.busy, onClick = { store.run(WorkflowModel.text(row, "id")!!) }, voiceLabel = "Run") { Text("Run") }
            }
        }
        if (store.documents.isNotEmpty()) Text("Stored files: " + store.documents.joinToString(", ") { WorkflowModel.text(it, "name") ?: "" }, style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    }
}
