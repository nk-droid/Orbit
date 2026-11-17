package com.orbit.app

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics

@Composable fun WelcomeLayout(phase: String = "idle", caption: String? = null, orbitEnabled: Boolean = true, orbitLabel: String = "Read prompt aloud", onOrbit: () -> Unit, assistantActions: @Composable () -> Unit, content: @Composable () -> Unit) {
    val glass = orbitGlassPalette()
    val presence: @Composable (Boolean, Dp) -> Unit = { compact, orbSize ->
        Column(horizontalAlignment = if (compact) Alignment.Start else Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(18.dp)) {
            val mark: @Composable () -> Unit = {
                FilledTonalIconButton(onClick = onOrbit, enabled = orbitEnabled, modifier = Modifier.size(if (compact) 76.dp else orbSize).semantics { contentDescription = orbitLabel }, colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = androidx.compose.ui.graphics.Color.Transparent)) {
                    OrbitPresence(phase, Modifier.fillMaxSize())
                }
            }
            val identity: @Composable () -> Unit = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) { Text("ORBIT", fontFamily = orbitDisplay, style = MaterialTheme.typography.titleLarge, color = glass.accent); if (!caption.isNullOrBlank()) Text(caption, style = MaterialTheme.typography.bodyMedium, color = glass.muted) }
            }
            if (compact) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(20.dp)) { mark(); identity() }
            else { mark(); identity() }
            assistantActions()
        }
    }
    Box(Modifier.fillMaxSize()) {
        OrbitGlassBackdrop()
        BoxWithConstraints(Modifier.fillMaxSize().systemBarsPadding().imePadding()) {
            val orbSize = (maxHeight * 0.35f).coerceIn(150.dp, 260.dp)
            if (maxWidth >= 760.dp) {
                Row(Modifier.fillMaxSize().padding(horizontal = 40.dp), horizontalArrangement = Arrangement.spacedBy(48.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f), contentAlignment = Alignment.Center) { presence(false, orbSize) }
                    Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(vertical = 32.dp), horizontalAlignment = Alignment.CenterHorizontally) { Column(Modifier.widthIn(max = 480.dp).fillMaxWidth()) { content() } }
                }
            } else {
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp), verticalArrangement = Arrangement.spacedBy(30.dp)) { presence(true, 76.dp); content() }
            }
        }
    }
}
