package com.orbit.app

import androidx.compose.animation.core.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex

/**
 * The Orbit screen between the top bar and the dock (spec: .kiro/specs/card-layout). The orb stays at the center of the stage on
 * large screens; cards sit in slots around it, overlap with the newest on top, and pop out of the orb.
 */
@Composable
fun OrbitStage(cards: TaskCardStore, reminders: RemindersViewModel, workspace: WorkspaceStore, stopVoice: () -> Unit, browse: BrowserSessionStore?, workflows: WorkflowStore?, tasks: TaskStore?, onSources: () -> Unit,
               notion: NotionStore?, github: GitHubStore?, phase: String, label: String, reply: String, error: String?, notice: String, running: Boolean, toggle: () -> Unit, modifier: Modifier = Modifier, group: ApprovalGroup? = null) {
    val glass = orbitGlassPalette()
    BoxWithConstraints(modifier.fillMaxWidth()) {
        val stageW = maxWidth.value.toInt(); val stageH = maxHeight.value.toInt()
        LaunchedEffect(stageW, stageH) { cards.setStage(stageW, stageH) }
        val layout = cards.layoutState; val orb = layout.orb
        val scrolls = layout.contentHeight > stageH
        Box(Modifier.fillMaxSize().then(if (scrolls) Modifier.verticalScroll(rememberScrollState()) else Modifier)) {
            Box(Modifier.fillMaxWidth().height(layout.contentHeight.dp)) {
                val size by animateDpAsState(orb.size.dp, tween(240), label = "orb size")
                val cx by animateDpAsState(orb.x.dp, tween(240), label = "orb x")
                val cy by animateDpAsState(orb.y.dp, tween(240), label = "orb y")
                // The orb pulses once as a card opens.
                val pulse = remember { Animatable(1f) }
                val openIds = cards.visible.map { it.id }
                val seen = remember { mutableSetOf<String>() }
                LaunchedEffect(openIds) { if (openIds.any { seen.add(it) }) { pulse.animateTo(LayoutConfig.num("animation", "orbPulseScale").toFloat(), tween(90)); pulse.animateTo(1f, tween(90)) } }
                Box(Modifier.offset(cx - size / 2, cy - size / 2).size(size).zIndex(100f).graphicsLayer { scaleX = pulse.value; scaleY = pulse.value }) {
                    FilledTonalIconButton(onClick = toggle, modifier = Modifier.fillMaxSize().semantics { contentDescription = if (running) "End Orbit conversation" else "Talk to Orbit" }, colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = Color.Transparent)) { OrbitPresence(phase, Modifier.fillMaxSize()) }
                }
                val docked = orb.mode == "docked"
                val textModifier = if (docked) Modifier.offset((orb.x + 56).dp, 18.dp).width(minOf(stageW / 2 - 72, 420).dp)
                    else Modifier.offset((orb.x - layout.zone.w / 2).dp, (orb.y + orb.size / 2 + 20).dp).width(layout.zone.w.dp)
                Column(textModifier.zIndex(2f), horizontalAlignment = if (docked) Alignment.Start else Alignment.CenterHorizontally) {
                    if (!docked) {
                        Text(label.uppercase(), fontFamily = orbitDisplay, fontSize = 13.sp, letterSpacing = 3.sp, color = if (phase == "approval") glass.warm else if (phase == "error") glass.alert else glass.accent)
                        Spacer(Modifier.height(16.dp))
                    }
                    Box(Modifier.heightIn(max = if (docked) 40.dp else 150.dp).then(if (docked) Modifier else Modifier.verticalScroll(rememberScrollState()))) {
                        if (error == null && reply.isNotBlank() && !docked) LightText(reply, size = 16.sp)
                        else Text(error ?: if (reply.isBlank()) "Type a thought. Or tap Orbit to talk." else RichText.plainText(RichText.parseLight(reply)).ifBlank { reply }, fontFamily = if (reply.isNotEmpty() && error == null) orbitDisplay else orbitBody, fontSize = if (docked || reply.isEmpty()) 13.sp else 16.sp,
                            maxLines = if (docked) 1 else Int.MAX_VALUE, overflow = TextOverflow.Ellipsis, textAlign = if (docked || reply.isNotEmpty()) TextAlign.Start else TextAlign.Center,
                            color = if (error != null) glass.alert else if (reply.isEmpty()) glass.muted else glass.ink)
                    }
                    if (!docked && notice.isNotBlank()) Text(notice, Modifier.padding(top = 12.dp), style = MaterialTheme.typography.bodySmall, color = glass.muted, textAlign = TextAlign.Center)
                    val conflict = reminders.queue.firstOrNull { it.has("error") }
                    if (!docked && conflict != null) {
                        Text(conflict.optString("error"), style = MaterialTheme.typography.bodySmall, color = glass.alert, textAlign = TextAlign.Center)
                        OrbitButton(onClick = { reminders.perform { reminders.discard(conflict.getString("id")) } }) { Text("Use latest saved version") }
                    }
                }
                TaskCards(cards, reminders, workspace, stopVoice, browse, workflows, tasks, onSources, stage = true, notion = notion, github = github, group = group)
            }
        }
    }
}
