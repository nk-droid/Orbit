package com.orbit.app
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.*
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
private val stepWords = mapOf("planned" to "Planned", "awaiting_approval" to "Waiting for approval", "applying" to "Creating…", "succeeded" to "Reminder created", "failed" to "Not created", "cancelled" to "Cancelled", "done" to "Done", "skipped" to "Skipped")
private fun whenText(value: String?) = value?.let { runCatching { DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withZone(ZoneId.systemDefault()).format(Instant.parse(it)) }.getOrNull() } ?: ""
/** One task on every device: status, where it started and continues, who approved, and each step's real result. */
@Composable
fun TaskPlanCard(store: TaskStore, taskId: String, showReminder: (String) -> Unit) {
    val glass = orbitGlassPalette()
    val task = store.tasks.firstOrNull { TaskModel.text(it, "id") == taskId }
    if (task == null) { Text("This task is no longer on this device.", style = MaterialTheme.typography.bodySmall, color = glass.muted); return }
    val lines = TaskModel.indicators(task)
    val status = TaskModel.text(task, "status")
    val approval = task["approval"] as? JsonObject
    val focus = task["focusDevice"] as? JsonObject
    val queued = store.pending(taskId); val failed = queued.firstOrNull { it.errorCode != null }
    var error by remember(taskId) { mutableStateOf("") }
    fun act(run: () -> Unit) { error = ""; try { run() } catch (cause: Exception) { error = Plain.of(cause, "Could not do that.") } }
    val waiting = status == "awaiting_approval" && TaskModel.text(approval, "decision") == "pending"
    val open = status !in listOf("completed", "cancelled", "expired", "executing")
    val steps = (task["steps"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
    val toCreate = steps.count { TaskModel.text(it, "kind") == "reminder.create" && TaskModel.text(it, "status") != "succeeded" }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(lines.label + (TaskModel.text(task, "summary")?.takeIf { it.isNotBlank() }?.let { " · $it" } ?: ""), style = MaterialTheme.typography.bodyMedium, color = glass.ink)
        Text(lines.origin, style = MaterialTheme.typography.labelSmall, color = glass.muted)
        lines.focus?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = glass.muted) }
        lines.approval?.let { Text(it + (TaskModel.text(approval, "decidedAt")?.let { at -> " · " + whenText(at) } ?: ""), style = MaterialTheme.typography.labelSmall, color = glass.muted) }
        if (waiting) Text("Requested on " + TaskModel.deviceLabel(approval!!["requestedByDevice"] as JsonObject) + " · expires " + whenText(TaskModel.text(approval, "expiresAt")), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        steps.forEach { step ->
            val id = TaskModel.text(step, "id") ?: return@forEach; val stepStatus = TaskModel.text(step, "status") ?: ""; val title = TaskModel.text(step, "title") ?: ""
            if (TaskModel.text(step, "kind") == "checklist") Row(verticalAlignment = Alignment.CenterVertically) {
                OrbitCheckbox(stepStatus == "done", { done -> act { store.setStep(taskId, id, done) } }, enabled = open && queued.isEmpty(), modifier = Modifier.semantics { contentDescription = title })
                Text(title, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = if (stepStatus == "done") glass.muted else glass.ink, textDecoration = if (stepStatus == "done") TextDecoration.LineThrough else null)
            } else Column(Modifier.padding(start = 4.dp)) {
                Text(title, style = MaterialTheme.typography.bodyMedium, color = glass.ink)
                Text(TaskModel.stepTime(step), style = MaterialTheme.typography.labelSmall, color = glass.muted)
                val result = (step["result"] as? JsonObject)?.let { TaskModel.text(it, "error") }
                Text((stepWords[stepStatus] ?: stepStatus) + (result?.let { " — $it" } ?: ""), style = MaterialTheme.typography.labelSmall, color = if (stepStatus == "failed") MaterialTheme.colorScheme.error else glass.muted)
                val reminderId = TaskModel.text(step["result"] as? JsonObject, "reminderId")
                if (stepStatus == "succeeded" && reminderId != null) OrbitButton(onClick = { showReminder(reminderId) }, voiceLabel = "Show reminder") { Text("Show reminder") }
            }
        }
        if (waiting && toCreate > 0) Text("Approving creates $toCreate reminder${if (toCreate == 1) "" else "s"} on your account.", style = MaterialTheme.typography.bodySmall, color = glass.ink)
        if (queued.isNotEmpty() && failed == null) Text(if (store.online) "${verb(queued.first())} is sending from this device…" else "${verb(queued.first())} is saved on this device and will send when Orbit is online.", style = MaterialTheme.typography.labelSmall, color = glass.muted, modifier = Modifier.semantics { contentDescription = "Pending change" })
        failed?.let { Text(it.errorMessage ?: "", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall); OrbitButton(onClick = { store.discard(taskId) }, voiceLabel = "Discard my change") { Text("Discard my change") } }
        if (!store.online) Text("Last confirmed " + (store.lastConfirmed?.let(::whenText)?.ifBlank { null } ?: "never") + ".", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        if (waiting) Text(Confirmations.CARD_HINT, style = MaterialTheme.typography.labelSmall, color = glass.muted)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (waiting) OrbitButton(kind = OrbitButtonKind.Primary, enabled = queued.isEmpty(), onClick = { act { store.approve(taskId) } }, voiceLabel = "Approve") { Text("Approve") }
            if (waiting) OrbitButton(enabled = queued.isEmpty(), onClick = { act { store.reject(taskId) } }, voiceLabel = "Reject") { Text("Reject") }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (open && (focus?.get("current") as? JsonPrimitive)?.booleanOrNull != true) OrbitButton(enabled = queued.isEmpty(), onClick = { act { store.continueHere(taskId) } }, voiceLabel = "Continue here") { Text("Continue here") }
        }
    }
}
private fun verb(command: TaskCommand) = when (command.type) { "approve" -> "Approval"; "reject" -> "Rejection"; "cancel" -> "Cancel"; "focus" -> "Continue here"; else -> "Your change" }
