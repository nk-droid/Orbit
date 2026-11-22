package com.orbit.app

import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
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
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.animation.core.*
import androidx.compose.foundation.clickable
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.zIndex
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.time.Instant

@Composable
fun TaskCards(store: TaskCardStore, reminders: RemindersViewModel, workspace: WorkspaceStore, stopVoice: () -> Unit, browse: BrowserSessionStore? = null, workflows: WorkflowStore? = null, tasks: TaskStore? = null, onSources: () -> Unit = {}, stage: Boolean = false, notion: NotionStore? = null, github: GitHubStore? = null, group: ApprovalGroup? = null) {
    val glass = orbitGlassPalette()
    val layout = store.layoutState
    val placed = layout.placements.associateBy { it.id }
    val ghosts = remember { mutableStateListOf<Triple<String, String, Box>>() }
    val known = remember { mutableMapOf<String, Pair<String, Box>>() }
    if (stage) {
        // A card that just left the stage shrinks into the orb, then is removed.
        LaunchedEffect(store.cards.map { it.id + it.minimized }, layout) {
            val now = store.cards.filter { !it.minimized }.mapNotNull { card -> placed[card.id]?.rect?.let { card.id to (card.title to it) } }.toMap()
            known.filterKeys { it !in now }.forEach { (id, value) -> ghosts.add(Triple("$id:${System.nanoTime()}", value.first, value.second)) }
            known.clear(); known.putAll(now)
        }
    }
    DeckContainer(stage) {
        if (stage) ghosts.toList().forEach { ghost -> key(ghost.first) { CardGhost(ghost.third, layout.orb) { ghosts.remove(ghost) } } }
        reminders.error?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        val maximized = store.maximizedId?.let { id -> store.cards.firstOrNull { it.id == id } }
        if (!stage && maximized != null && store.cards.size > 1) Text("+${store.cards.size - 1} more card${if (store.cards.size == 2) "" else "s"} · go back or restore size to see them", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        (if (stage) store.visible.sortedByDescending { placed[it.id]?.z ?: 0 } else if (maximized != null) listOf(maximized) else store.visible.reversed()).forEach { card ->
            key(card.id) {
                val big = card.id == store.maximizedId
                val attention = store.needsAttention(card)
                val place = placed[card.id]
                val status = card.workspace?.optString("status") ?: card.status
                val tone = if (card.kind == "task") (if (status in listOf("awaiting_approval", "needs_attention")) glass.warm else if (status == "completed") glass.ok else if (status in listOf("expired", "cancelled")) glass.alert else glass.accent) else if ((card.kind == "workspace" || card.kind == "browser_session" || card.kind == "notion_review" || card.kind == "github_review" || card.kind == "pending_changes") && status in listOf("pending", "confirmation_required")) glass.warm else if (card.kind.startsWith("workflow") && status in listOf("waiting_user", "waiting_approval", "needs_review", "paused")) glass.warm else if (status in listOf("error", "conflict", "failed", "unknown")) glass.alert else if (status in listOf("succeeded", "synced", "completed", "saved")) glass.ok else glass.accent
                if (stage && (place?.rect == null || place.hidden)) { /* not on the stage */ } else
                StageBox(if (stage) place else null, layout.orb, onPress = { store.raise(card.id) }) {
                Column(Modifier.fillMaxWidth().then(if (stage) Modifier.fillMaxHeight() else if (big) Modifier.heightIn(min = 420.dp) else Modifier).orbitGlassSurface(glass, 8.dp).orbitCardCorners(tone.copy(alpha = 0.7f))
                    .semantics { customActions = listOf(
                        CustomAccessibilityAction(if (big) "Restore ${card.title} to normal size" else "Maximize ${card.title}") { if (big) store.unmaximize() else store.maximize(card.id); true },
                        CustomAccessibilityAction("Minimize ${card.title}") { store.minimize(card.id); true },
                        CustomAccessibilityAction("Close ${card.title}") { store.dismiss(card.id); true }) }) {
                    Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.Top) {
                        Text(if (card.kind == "chart") "▥" else if (card.kind == "checklist") "✓" else if (card.kind.startsWith("reminder")) "◷" else if (card.kind == "google_accounts") "G" else if (card.kind == "workspace") "↗" else if (card.kind.startsWith("notion")) "N" else if (card.kind.startsWith("github")) "GH" else if (card.kind == "browser_session") "◎" else if (card.kind.startsWith("workflow")) "↻" else if (card.kind == "task") "☑" else if (card.kind in listOf("places", "route", "weather")) "⌖" else if (card.kind.startsWith("mail")) "✉" else if (card.kind == "chat_messages") "✎" else "≡", Modifier.size(28.dp).border(1.dp, tone.copy(alpha = 0.4f), RoundedCornerShape(4.dp)).background(tone.copy(alpha = 0.06f)).wrapContentSize(), color = tone, fontFamily = orbitMono)
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(when (card.kind) { "places", "route", "weather" -> "GOOGLE MAPS"; "mail_list", "mail_thread" -> "GMAIL · UNTRUSTED CONTENT"; "chat_messages" -> "GOOGLE CHAT · UNTRUSTED CONTENT"; "memory" -> "MEMORY · ALL YOUR DEVICES"; "task" -> "TASK · CONTINUES ON ANY OF YOUR DEVICES"; "workflow_draft" -> "WORKFLOW DRAFT · REVIEW BEFORE SAVING"; "workflow_run" -> "WORKFLOW RUN"; "workflows" -> "SAVED WORKFLOWS"; "browser_session" -> "ORBIT BROWSER · SIGNED OUT, ON ORBIT’S SERVER"; "workspace", "google_accounts" -> "GOOGLE WORKSPACE"; "notion_accounts" -> "NOTION"; "notion_review" -> "NOTION · REVIEW BEFORE ANYTHING CHANGES"; "notion_list", "notion_page", "notion_pages" -> "NOTION · UNTRUSTED CONTENT"; "pending_changes" -> "PENDING CHANGES · NOTHING RUNS UNTIL YOU APPROVE"; "github_accounts" -> "GITHUB"; "github_review" -> "GITHUB · REVIEW BEFORE ANYTHING CHANGES"; "github_list", "github_item", "github_code" -> "GITHUB · UNTRUSTED CONTENT"; "checklist" -> "SUGGESTED CHECKLIST · THIS SESSION"; "note" -> "NOTE · THIS SESSION"; "chart" -> "GRAPH · THIS SESSION"; "result" -> "ACTION RESULT"; else -> "REMINDERS" }, style = MaterialTheme.typography.labelSmall, color = glass.muted, letterSpacing = 1.sp)
                            Text(card.title, style = MaterialTheme.typography.titleMedium)
                        }
                        if (attention) Text("NEEDS YOU", fontFamily = orbitMono, fontSize = 8.sp, color = glass.warm, modifier = Modifier.padding(top = 8.dp, end = 4.dp))
                        IconButton(onClick = { if (big) store.unmaximize() else store.maximize(card.id) }, modifier = Modifier.size(34.dp).semantics { contentDescription = if (big) "Restore ${card.title} to normal size" else "Maximize ${card.title}" }) { Text(if (big) "⤡" else "⤢", fontSize = 17.sp, color = glass.muted) }
                        IconButton(onClick = { store.minimize(card.id) }, modifier = Modifier.size(34.dp).semantics { contentDescription = "Minimize ${card.title} card" }) { Text("−", fontSize = 21.sp, color = glass.muted) }
                        IconButton(onClick = { store.dismiss(card.id) }, modifier = Modifier.size(32.dp).semantics { contentDescription = "Close ${card.title} card" }) { Text("×", fontSize = 21.sp, color = glass.muted) }
                    }
                    HorizontalDivider(color = glass.muted.copy(alpha = 0.16f))
                    Column(Modifier.fillMaxWidth().then(if (stage) Modifier.weight(1f).verticalScroll(rememberScrollState()) else Modifier).padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (card.kind == "browser_session") browse?.let { BrowserSessionCard(it) }
                    if (card.kind == "workflow_draft") workflows?.let { w -> card.workflowRef?.let { WorkflowDraftCard(w, it) } }
                    if (card.kind == "workflow_run") workflows?.let { w -> card.workflowRef?.let { WorkflowRunCard(w, it) } }
                    if (card.kind == "workflows") workflows?.let { WorkflowListCard(it) }
                    card.data?.let { data -> when (card.kind) { "places", "route", "weather" -> MapsResultCard(data, onSources); "mail_list" -> MailListCard(data); "mail_thread" -> MailThreadCard(data); "chat_messages" -> ChatMessagesCard(data); "memory" -> MemoryCardBody(data) } }
                    if (card.kind == "task") tasks?.let { t -> card.taskRef?.let { ref -> TaskPlanCard(t, ref) { id -> store.recordReminder(JSONObject().put("action", "create"), JSONObject().put("status", "synced").put("reminder", JSONObject().put("id", id)), reminders) } } }
                    if (card.kind == "notion_accounts") notion?.let { NotionAccountsCard(it, stopVoice) }
                    if (card.kind == "notion_review") notion?.let { store -> card.notion?.let { NotionReviewCard(it, store, stopVoice) } }
                    if (card.kind == "notion_list") card.data?.let { NotionListCard(it, stopVoice) }
                    if (card.kind == "notion_page") card.data?.let { NotionPageCard(it, stopVoice) }
                    if (card.kind == "notion_pages") card.data?.let { NotionPagesCard(it, stopVoice) }
                    if (card.kind == "pending_changes") group?.let { PendingChangesCard(it) }
                    if (card.kind == "github_accounts") github?.let { GitHubAccountsCard(it, stopVoice) }
                    if (card.kind == "github_review") github?.let { store -> card.github?.let { GitHubReviewCard(it, store, stopVoice) } }
                    if (card.kind == "github_list") card.data?.let { GitHubListCard(it, stopVoice) }
                    if (card.kind == "github_item") card.data?.let { GitHubItemCard(it, stopVoice) }
                    if (card.kind == "github_code") card.data?.let { GitHubCodeCard(it, stopVoice) }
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
}

/** The deck is a column in flow layouts (setup) and a free-positioning box on the stage. */
@Composable private fun DeckContainer(stage: Boolean, content: @Composable () -> Unit) {
    if (stage) Box(Modifier.fillMaxSize()) { content() }
    else Column(Modifier.widthIn(max = 560.dp).fillMaxWidth().padding(bottom = 18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) { content() }
}

private fun reducedMotion(context: android.content.Context) = android.provider.Settings.Global.getFloat(context.contentResolver, android.provider.Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
private val popEasing = CubicBezierEasing(0.2f, 0.9f, 0.25f, 1f)
private var batchAt = 0L
private var batchCount = 0

/** A card's place on the stage. It pops out from behind the orb when first composed, then glides between places. */
@Composable private fun StageBox(place: Placement?, orb: OrbPlace, onPress: () -> Unit = {}, content: @Composable () -> Unit) {
    val rect = place?.rect
    if (place == null || rect == null) { content(); return }
    val press = rememberUpdatedState(onPress)
    val density = LocalDensity.current
    val reduced = reducedMotion(LocalContext.current)
    val entry = remember { Animatable(if (reduced) 1f else 0f) }
    val delayMs = remember { val now = System.currentTimeMillis(); if (now - batchAt > 80) batchCount = 0; val value = minOf(batchCount, LayoutConfig.num("animation", "staggerMax").toInt() - 1) * LayoutConfig.num("animation", "staggerMs").toInt(); batchCount++; batchAt = now; value }
    LaunchedEffect(Unit) { if (entry.value < 1f) { delay(delayMs.toLong()); entry.animateTo(1f, tween(LayoutConfig.num("animation", "popMs").toInt(), easing = popEasing)) } }
    val shift = LayoutConfig.num("animation", "shiftMs").toInt()
    val x by animateIntAsState(rect.x, tween(if (reduced) 0 else shift), label = "x")
    val y by animateIntAsState(rect.y, tween(if (reduced) 0 else shift), label = "y")
    val w by animateIntAsState(rect.w, tween(if (reduced) 0 else shift), label = "w")
    val h by animateIntAsState(rect.h, tween(if (reduced) 0 else shift), label = "h")
    val start = LayoutConfig.num("animation", "startScale").toFloat()
    val t = entry.value
    val scale = if (reduced) 1f else start + (1f - start) * t
    val ox = orb.x - w * start / 2f; val oy = orb.y - h * start / 2f
    Box(Modifier.offset { with(density) { IntOffset((if (reduced) x.toFloat() else ox + (x - ox) * t).dp.roundToPx(), (if (reduced) y.toFloat() else oy + (y - oy) * t).dp.roundToPx()) } }
        .size(w.dp, h.dp).zIndex(place.z.toFloat()).graphicsLayer { scaleX = scale; scaleY = scale; alpha = t; transformOrigin = TransformOrigin(0f, 0f) }
        // Each card is independent: any touch on it brings it to the front without consuming the touch.
        .pointerInput(Unit) { awaitEachGesture { awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial); press.value() } }) { content() }
}

/** The ghost of a card that left the stage: it shrinks into the orb and fades. */
@Composable private fun CardGhost(rect: Box, orb: OrbPlace, done: () -> Unit) {
    val glass = orbitGlassPalette(); val density = LocalDensity.current
    val reduced = reducedMotion(LocalContext.current)
    val t = remember { Animatable(0f) }
    LaunchedEffect(Unit) { t.animateTo(1f, tween(if (reduced) LayoutConfig.num("animation", "reducedMs").toInt() else LayoutConfig.num("animation", "closeMs").toInt(), easing = popEasing)); done() }
    val start = LayoutConfig.num("animation", "startScale").toFloat()
    val scale = if (reduced) 1f else 1f + (start - 1f) * t.value
    val cx = rect.x + rect.w / 2f; val cy = rect.y + rect.h / 2f
    val px = if (reduced) cx else cx + (orb.x - cx) * t.value; val py = if (reduced) cy else cy + (orb.y - cy) * t.value
    Box(Modifier.offset { with(density) { IntOffset((px - rect.w * scale / 2f).dp.roundToPx(), (py - rect.h * scale / 2f).dp.roundToPx()) } }.size(rect.w.dp, rect.h.dp)
        .graphicsLayer { scaleX = scale; scaleY = scale; alpha = 1f - t.value; transformOrigin = TransformOrigin(0f, 0f) }.orbitGlassSurface(glass, 8.dp))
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
    val waiting = background.count { store.needsAttention(it) }
    if (background.isNotEmpty()) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("IN BACKGROUND · ${background.size}" + if (waiting > 0) " · $waiting NEED${if (waiting == 1) "S" else ""} YOU" else "", fontFamily = orbitMono, fontSize = 9.sp, color = if (waiting > 0) glass.warm else glass.muted)
        background.forEach { card ->
            val attention = store.needsAttention(card)
            OutlinedButton(onClick = { store.restore(card.id) }, shape = RoundedCornerShape(4.dp), modifier = Modifier.semantics { contentDescription = "Restore ${card.title} card" + if (attention) ", needs you" else "" }, contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) { Text((if (attention) "● " else "") + card.title + "  ↗", fontSize = 11.sp, maxLines = 1) }
            TextButton(onClick = { store.maximize(card.id) }, modifier = Modifier.semantics { contentDescription = "Maximize ${card.title}" }, contentPadding = PaddingValues(horizontal = 6.dp)) { Text("⤢", fontSize = 14.sp) }
            TextButton(onClick = { store.dismiss(card.id) }, modifier = Modifier.semantics { contentDescription = "Close ${card.title} card" }, contentPadding = PaddingValues(horizontal = 6.dp)) { Text("×", fontSize = 16.sp) }
        }
        if (background.size > 1) TextButton(onClick = { store.restoreAll() }) { Text("Restore all", fontSize = 11.sp) }
    }
}

/** Undo for the last close, and deck notices. */
@Composable fun CardUndo(store: TaskCardStore) {
    val glass = orbitGlassPalette(); val notice = store.notice
    if (notice.undoCount > 0 || notice.text.isNotBlank()) Row(Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 6.dp).background(glass.surface.copy(alpha = 0.9f), RoundedCornerShape(6.dp)).padding(horizontal = 14.dp).semantics { liveRegion = LiveRegionMode.Polite }, verticalAlignment = Alignment.CenterVertically) {
        Text(if (notice.undoCount > 1) "Closed ${notice.undoCount} cards" else if (notice.undoCount == 1) "Closed ‘${notice.undoTitle ?: "card"}’" else notice.text, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = glass.muted)
        if (notice.undoCount > 0) TextButton(onClick = { store.undo() }) { Text("Undo") } else TextButton(onClick = { store.clearNotice() }, modifier = Modifier.semantics { contentDescription = "Dismiss notice" }) { Text("×") }
    }
}
