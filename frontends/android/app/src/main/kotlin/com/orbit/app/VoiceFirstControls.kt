package com.orbit.app

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.LifecycleOwner

/** A collapsed-by-default section ("Manage", "Details"). The header row toggles it. */
@Composable fun OrbitDisclosure(title: String, modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    val glass = orbitGlassPalette()
    var open by remember { mutableStateOf(false) }
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(role = Role.Button, onClickLabel = if (open) "Hide $title" else "Show $title") { open = !open }
            .semantics { contentDescription = title; stateDescription = if (open) "Expanded" else "Collapsed" }, verticalAlignment = Alignment.CenterVertically) {
            Text(if (open) "▾" else "▸", color = glass.muted, fontSize = 13.sp); Spacer(Modifier.width(6.dp))
            Text(title, fontFamily = orbitBody, fontSize = 13.sp, color = glass.accent)
        }
        if (open) Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
}

/** An icon button that opens a small menu. [label] is the accessible name of the button. */
@Composable fun OrbitMenuButton(label: String, glyph: String, items: List<Pair<String, () -> Unit>>, enabled: Boolean = true, size: androidx.compose.ui.unit.Dp = 36.dp) {
    var open by remember { mutableStateOf(false) }
    // The menu's items are named by voice even while it is closed ("Snooze 10 min"), as long as the button is shown and enabled.
    items.forEach { (text, action) -> key(text) { val latest by rememberUpdatedState(action); VoiceControlEntry(text, enabled) { latest() } } }
    Box {
        OrbitIconButton(onClick = { open = true }, description = label, enabled = enabled, size = size, modifier = Modifier.semantics { contentDescription = label }, voiceLabel = null) { Text(glyph, fontSize = 16.sp) }
        DropdownMenu(open, { open = false }) { items.forEach { (text, action) -> DropdownMenuItem(text = { Text(text) }, onClick = { open = false; action() }) } }
    }
}

/** Runs [action] each time the app returns to the foreground (automatic refresh instead of a Refresh button). */
@Composable fun OnForeground(action: () -> Unit) {
    val latest = rememberUpdatedState(action)
    val lifecycle = (LocalContext.current as? LifecycleOwner)?.lifecycle
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_RESUME) latest.value() }
        lifecycle?.addObserver(observer)
        onDispose { lifecycle?.removeObserver(observer) }
    }
}
