package com.orbit.app

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.border
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject
import java.time.Instant

@Composable
fun TaskCards(store: TaskCardStore, reminders: RemindersViewModel, workspace: WorkspaceStore, stopVoice: () -> Unit) {
    val glass = orbitGlassPalette()
    Column(Modifier.widthIn(max = 560.dp).fillMaxWidth().padding(bottom = 18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        reminders.error?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        store.visible.reversed().forEach { card ->
            key(card.id) {
                val status = card.workspace?.optString("status") ?: card.status
                val tone = if (card.kind == "workspace" && status in listOf("pending", "confirmation_required")) glass.warm else if (status in listOf("error", "conflict", "failed", "unknown")) glass.alert else if (status in listOf("succeeded", "synced")) glass.ok else glass.accent
                Column(Modifier.fillMaxWidth().orbitGlassSurface(glass, 8.dp).orbitCardCorners(tone.copy(alpha = 0.7f))) {
                    Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.Top) {
                        Text(if (card.kind == "chart") "▥" else if (card.kind == "checklist") "✓" else if (card.kind.startsWith("reminder")) "◷" else if (card.kind == "google_accounts") "G" else if (card.kind == "workspace") "↗" else "≡", Modifier.size(28.dp).border(1.dp, tone.copy(alpha = 0.4f), RoundedCornerShape(4.dp)).background(tone.copy(alpha = 0.06f)).wrapContentSize(), color = tone, fontFamily = orbitMono)
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(when (card.kind) { "workspace", "google_accounts" -> "GOOGLE WORKSPACE"; "checklist" -> "SUGGESTED CHECKLIST · THIS SESSION"; "note" -> "NOTE · THIS SESSION"; "chart" -> "GRAPH · THIS SESSION"; "result" -> "ACTION RESULT"; else -> "REMINDERS" }, style = MaterialTheme.typography.labelSmall, color = glass.muted, letterSpacing = 1.sp)
                            Text(card.title, style = MaterialTheme.typography.titleMedium)
                        }
                        IconButton(onClick = { store.minimize(card.id) }, modifier = Modifier.size(34.dp).semantics { contentDescription = "Minimize ${card.title} card" }) { Text("−", fontSize = 21.sp, color = glass.muted) }
                        IconButton(onClick = { store.dismiss(card.id) }, modifier = Modifier.size(32.dp).semantics { contentDescription = "Dismiss ${card.title} card" }) { Text("×", fontSize = 21.sp, color = glass.muted) }
                    }
                    HorizontalDivider(color = glass.muted.copy(alpha = 0.16f))
                    Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (card.kind == "google_accounts") GoogleAccountsCard(workspace, stopVoice)
                    if (card.kind == "workspace") card.workspace?.let { WorkspaceActionCard(it, workspace, stopVoice) }
                    if (card.body.isNotEmpty()) Text(card.body, style = MaterialTheme.typography.bodyMedium, color = if (card.status in listOf("error", "conflict")) MaterialTheme.colorScheme.error else glass.ink)
                    if (card.kind == "chart") card.chart?.let { ChartCard(it) }
                    if (card.kind == "checklist") {
                        card.items.forEachIndexed { index, text ->
                            Row(verticalAlignment = Alignment.Top) {
                                Checkbox(index in card.checked, { store.toggle(card.id, index) }, modifier = Modifier.semantics { contentDescription = text })
                                Text(text, Modifier.weight(1f).padding(top = 12.dp), style = MaterialTheme.typography.bodyMedium, color = if (index in card.checked) glass.muted else glass.ink, textDecoration = if (index in card.checked) androidx.compose.ui.text.style.TextDecoration.LineThrough else null)
                            }
                        }
                        Text("${card.checked.size} of ${card.items.size} checked · this session", style = MaterialTheme.typography.labelSmall, color = glass.muted)
                    }
                    if (card.kind == "reminder" || card.kind == "reminder_list") {
                        if (card.kind == "reminder_list") Text(if (card.status == "synced" && reminders.online && reminders.queue.isEmpty()) "Account snapshot" else "Device cache", style = MaterialTheme.typography.labelSmall, color = glass.muted)
                        val rows = card.reminderIds.mapNotNull { id -> reminders.items.find { it.id == id } }
                        if (rows.isEmpty() && card.kind == "reminder") Text("This reminder is no longer in this device’s current view.", style = MaterialTheme.typography.bodySmall, color = glass.muted)
                        Column(Modifier.heightIn(max = 300.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                            rows.forEach { item -> key(item.id) { ReminderCardRow(item, reminders, card.kind == "reminder_list") } }
                        }
                        Text(reminders.alertStatus.ifBlank { "Enable notifications in the menu." }, style = MaterialTheme.typography.labelSmall, color = glass.muted)
                        card.nextOffset?.let { offset -> TextButton(enabled = !reminders.syncing, onClick = { reminders.perform {
                            val args = JSONObject().put("action", "list").put("includeHistory", card.includeHistory).put("offset", offset)
                            val result = reminders.tool(args); store.recordReminder(args, result, reminders)
                        } }) { Text("Next page") } }
                    }
                    }
                }
            }
        }
    }
}

@Composable
private fun ReminderCardRow(item: OrbitReminder, reminders: RemindersViewModel, compact: Boolean) {
    val glass = orbitGlassPalette()
    val pending = reminders.queue.filter { it.optString("id") == item.id }
    val conflict = pending.firstOrNull { it.has("error") }
    fun change(action: String) = reminders.perform {
        reminders.enqueue(action, item.id, item.revision, due = if (action == "snooze") Instant.now().plusSeconds(600) else null, timezone = if (action == "snooze") reminders.deviceTimezone else null)
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        HorizontalDivider(color = glass.muted.copy(alpha = 0.15f))
        Text(item.title, style = MaterialTheme.typography.titleSmall)
        Text(if (conflict != null) "Needs review" else if (pending.isNotEmpty()) "Sync pending" else if (item.status == "pending") if (item.instant <= Instant.now()) "Overdue" else "Upcoming" else item.status.replaceFirstChar(Char::uppercase), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        Text(item.localLabel(reminders.deviceTimezone), style = MaterialTheme.typography.bodySmall, color = glass.muted)
        Text(conflict?.optString("error") ?: if (pending.isNotEmpty()) "Saved on this device · awaiting sync" else if (reminders.online) "Saved to your account" else "Device copy · offline", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        if (conflict != null) TextButton(onClick = { reminders.perform { reminders.discard(item.id) } }) { Text("Use latest saved version") }
        else if (item.status == "pending") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = { change("complete") }, modifier = Modifier.semantics { contentDescription = "Complete ${item.title}" }) { Text("Done") }
                if (!compact) TextButton(onClick = { change("snooze") }) { Text("Snooze 10 min") }
            }
            if (!compact) TextButton(onClick = { change("cancel") }) { Text("Cancel reminder") }
        } else TextButton(onClick = { change("reopen") }) { Text("Reopen") }
    }
}

@Composable fun TaskCardShelf(store: TaskCardStore) {
    val glass = orbitGlassPalette(); val background = store.cards.filter { it.minimized }
    if (background.isNotEmpty()) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("IN BACKGROUND · ${background.size}", fontFamily = orbitMono, fontSize = 9.sp, color = glass.muted)
        background.forEach { card -> OutlinedButton(onClick = { store.restore(card.id) }, shape = RoundedCornerShape(4.dp), modifier = Modifier.semantics { contentDescription = "Restore ${card.title} card" }, contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) { Text(card.title + "  ↗", fontSize = 11.sp, maxLines = 1) } }
    }
}
