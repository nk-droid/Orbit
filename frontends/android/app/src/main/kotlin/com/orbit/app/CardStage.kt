package com.orbit.app

import androidx.compose.animation.core.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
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
               notion: NotionStore?, github: GitHubStore?, phase: String, label: String, reply: String, error: String?, notice: String, running: Boolean, toggle: () -> Unit, modifier: Modifier = Modifier, group: ApprovalGroup? = null, ended: String? = null) {
    val glass = orbitGlassPalette()
    // clipToBounds: nothing drawn by the stage (reply text, cards) may reach the composer below it.
    BoxWithConstraints(modifier.fillMaxWidth().clipToBounds()) {
        val stageW = maxWidth.value.toInt(); val stageH = maxHeight.value.toInt()
        LaunchedEffect(stageW, stageH) { cards.setStage(stageW, stageH) }
        val layout = cards.layoutState
        // With the keyboard open or in a short landscape window there is no room under a centred orb: dock the orb at the top and
        // put the reply beside it, in a box that scrolls, so the text stays inside the stage and above the composer.
        val roomUnderOrb = layout.contentHeight.coerceAtLeast(stageH) - (layout.orb.y + layout.orb.size / 2 + 20) - 48
        val squeezed = layout.orb.mode != "docked" && roomUnderOrb < 64
        val orb = if (squeezed) OrbPlace(layout.orb.x, LayoutConfig.num("orb", "dockedTop").toInt() + LayoutConfig.num("orb", "docked").toInt() / 2, LayoutConfig.num("orb", "docked").toInt(), "docked") else layout.orb
        val scrolls = layout.contentHeight > stageH
        Box(Modifier.fillMaxSize().then(if (scrolls) Modifier.verticalScroll(rememberScrollState()) else Modifier)) {
            Box(Modifier.fillMaxWidth().height(layout.contentHeight.dp)) {
                // One curve for place and size, so the orb morphs between centre and dock instead of sliding and resizing apart.
                fun curve(point: String) = LayoutConfig.num("animation", "orbMoveCurve", point).toFloat()
                val move = remember { tween<androidx.compose.ui.unit.Dp>(LayoutConfig.num("animation", "orbMoveMs").toInt(), easing = CubicBezierEasing(curve("x1"), curve("y1"), curve("x2"), curve("y2"))) }
                val size by animateDpAsState(orb.size.dp, move, label = "orb size")
                val cx by animateDpAsState(orb.x.dp, move, label = "orb x")
                val cy by animateDpAsState(orb.y.dp, move, label = "orb y")
                // The orb pulses once as a card opens.
                val pulse = remember { Animatable(1f) }
                val openIds = cards.visible.map { it.id }
                val seen = remember { mutableSetOf<String>() }
                val half = remember { tween<Float>(LayoutConfig.num("animation", "orbPulseMs").toInt() / 2, easing = FastOutSlowInEasing) }
                LaunchedEffect(openIds) { if (openIds.any { seen.add(it) }) { pulse.animateTo(LayoutConfig.num("animation", "orbPulseScale").toFloat(), half); pulse.animateTo(1f, half) } }
                Box(Modifier.offset(cx - size / 2, cy - size / 2).size(size).zIndex(100f).graphicsLayer { scaleX = pulse.value; scaleY = pulse.value }) {
                    FilledTonalIconButton(onClick = toggle, modifier = Modifier.fillMaxSize().semantics { contentDescription = if (running) "End Orbit conversation" else "Talk to Orbit" }, colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = Color.Transparent)) { OrbitPresence(phase, Modifier.fillMaxSize()) }
                }
                val docked = orb.mode == "docked"
                val textY by animateDpAsState((if (docked) 18 else orb.y + orb.size / 2 + 20).dp, move, label = "orb text")
                val textModifier = if (docked) Modifier.offset((orb.x + 56).dp, textY).width(minOf(stageW / 2 - 72, 420).dp)
                    else Modifier.offset((orb.x - layout.zone.w / 2).dp, textY).width(layout.zone.w.dp)
                // The reply gets only the room that is left under the orb, so it scrolls inside the stage instead of running under the composer.
                val replyTop = if (docked) 18 else orb.y + orb.size / 2 + 20
                val replyRoom = (layout.contentHeight.coerceAtLeast(stageH) - replyTop - (if (docked) 0 else 40) - 8).coerceAtLeast(0)
                val oneLine = docked && !squeezed
                Column(textModifier.zIndex(2f), horizontalAlignment = if (docked) Alignment.Start else Alignment.CenterHorizontally) {
                    if (!docked) {
                        if (replyRoom > 0) Text(label.uppercase(), fontFamily = orbitDisplay, fontSize = 13.sp, letterSpacing = 3.sp, color = if (phase == "approval") glass.warm else if (phase == "error") glass.alert else glass.accent)
                        Spacer(Modifier.height(16.dp))
                    }
                    Box(Modifier.heightIn(max = if (oneLine) 40.dp else if (squeezed) replyRoom.dp else minOf(150, replyRoom).dp).then(if (oneLine) Modifier else Modifier.verticalScroll(rememberScrollState()))) {
                        if (error == null && reply.isNotBlank() && !oneLine) LightText(reply, size = if (squeezed) 14.sp else 16.sp)
                        else Text(error ?: if (reply.isBlank()) (ended ?: "Type a thought. Or tap Orbit to talk.") else RichText.plainText(RichText.parseLight(reply)).ifBlank { reply }, fontFamily = if (reply.isNotEmpty() && error == null) orbitDisplay else orbitBody, fontSize = if (docked || reply.isEmpty()) 13.sp else 16.sp,
                            maxLines = if (oneLine) 1 else Int.MAX_VALUE, overflow = TextOverflow.Ellipsis, textAlign = if (docked || reply.isNotEmpty()) TextAlign.Start else TextAlign.Center,
                            color = if (error != null) glass.alert else if (reply.isEmpty()) glass.muted else glass.ink)
                    }
                    if (!docked && notice.isNotBlank()) Text(notice, Modifier.padding(top = 12.dp), style = MaterialTheme.typography.bodySmall, color = glass.muted, textAlign = TextAlign.Center)
                    val conflict = reminders.queue.firstOrNull { it.has("error") }
                    if (!docked && conflict != null) {
                        Text(conflict.optString("error"), style = MaterialTheme.typography.bodySmall, color = glass.alert, textAlign = TextAlign.Center)
                        OrbitButton(onClick = { reminders.perform { reminders.discard(conflict.getString("id")) } }, voiceLabel = "Use latest saved version") { Text("Use latest saved version") }
                    }
                }
                TaskCards(cards, reminders, workspace, stopVoice, browse, workflows, tasks, onSources, stage = true, notion = notion, github = github, group = group)
            }
        }
    }
}
