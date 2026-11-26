package com.orbit.app
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.Text
import androidx.compose.material3.minimumInteractiveComponentSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
/**
 * Panels (Settings, Conversation, About Google): the Android counterpart of macOS `OrbitPanel`, `OrbitSettingsSection`,
 * `OrbitValueRow` and `OrbitSwitchStyle`. A panel is the card shell with an eyebrow and title, a hairline, a close button
 * and a scrolling body (no scroll bar, soft fade at the top and bottom edges).
 */
/** Fades the top and bottom edges of scrolling content instead of cutting it off. */
fun Modifier.orbitScrollFade(top: Dp = 10.dp, bottom: Dp = 18.dp): Modifier = graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }.drawWithContent {
    drawContent()
    val height = size.height
    if (height > 0f) {
        val t = (top.toPx() / height).coerceIn(0f, 0.45f); val b = (bottom.toPx() / height).coerceIn(0f, 0.45f)
        drawRect(Brush.verticalGradient(0f to Color.Transparent, t to Color.Black, (1f - b) to Color.Black, 1f to Color.Transparent), blendMode = BlendMode.DstIn)
    }
}
/** A panel shown as a dialog: the glass card centred in the window, capped to the screen height. */
@Composable fun OrbitPanelDialog(title: String, onClose: () -> Unit, eyebrow: String = "Orbit", closeLabel: String = "Done", content: @Composable ColumnScope.() -> Unit) {
    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        val maxHeight = (LocalConfiguration.current.screenHeightDp * 0.9f).dp
        Box(Modifier.fillMaxWidth().padding(horizontal = 16.dp), contentAlignment = Alignment.Center) {
            OrbitPanel(title, onClose, Modifier.widthIn(max = 520.dp).heightIn(max = maxHeight), eyebrow, closeLabel, content)
        }
    }
}
@Composable fun OrbitPanel(title: String, onClose: () -> Unit, modifier: Modifier = Modifier, eyebrow: String = "Orbit", closeLabel: String = "Done", content: @Composable ColumnScope.() -> Unit) {
    val glass = orbitGlassPalette()
    CompositionLocalProvider(LocalContentColor provides glass.ink) {
        ProvideTextStyle(TextStyle(fontFamily = orbitBody, fontSize = 13.sp, color = glass.ink)) {
            Column(modifier.fillMaxWidth().orbitCardShell(glass.accent, lifted = true)) {
                Row(Modifier.fillMaxWidth().padding(start = 22.dp, end = 16.dp, top = 12.dp, bottom = 12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(eyebrow.uppercase(), fontFamily = orbitMono, fontSize = 8.5.sp, letterSpacing = 1.2.sp, color = glass.muted, maxLines = 1)
                        Text(title, fontFamily = orbitDisplay, fontSize = 17.sp, fontWeight = FontWeight.Medium, color = glass.ink)
                    }
                    OrbitButton(onClick = onClose) { Text(closeLabel) }
                }
                OrbitCardDivider()
                Column(Modifier.weight(1f, fill = false).orbitScrollFade().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 18.dp), verticalArrangement = Arrangement.spacedBy(20.dp), content = content)
            }
        }
    }
}
/** A small mono label above an inset group holding the section's rows. */
@Composable fun OrbitSection(title: String, content: @Composable ColumnScope.() -> Unit) {
    val glass = orbitGlassPalette()
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(title.uppercase(), Modifier.padding(start = 4.dp), fontFamily = orbitMono, fontSize = 9.sp, letterSpacing = 1.2.sp, color = glass.muted)
        Column(Modifier.orbitInset(), verticalArrangement = Arrangement.spacedBy(12.dp), content = content)
    }
}
/** A read-only row: label on the left, value right-aligned and muted. */
@Composable fun OrbitValueRow(label: String, value: String) {
    val glass = orbitGlassPalette()
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.Top) {
        Text(label, color = glass.ink)
        Text(value, Modifier.weight(1f), color = glass.muted, textAlign = TextAlign.End)
    }
}
/** A settings switch: the label on the left, an accent capsule switch (36×21) on the right. */
@Composable fun OrbitSwitchRow(label: String, checked: Boolean, onCheckedChange: (Boolean) -> Unit, enabled: Boolean = true, voiceLabel: String? = null, voiceAliases: List<String> = emptyList()) {
    val latestChange by rememberUpdatedState(onCheckedChange)
    VoiceControlEntry(voiceLabel, enabled, "toggle", checked, voiceAliases) { value -> if (value != null) latestChange(value) }
    val glass = orbitGlassPalette()
    val knob by animateDpAsState(if (checked) 18.dp else 3.dp, tween(200), label = "switch knob")
    Row(Modifier.fillMaxWidth().minimumInteractiveComponentSize().graphicsLayer { alpha = if (enabled) 1f else 0.42f }
        .toggleable(value = checked, enabled = enabled, role = Role.Switch, onValueChange = onCheckedChange), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(label, Modifier.weight(1f), color = glass.ink)
        Box(Modifier.size(width = 36.dp, height = 21.dp).clip(CircleShape)
            .background(if (checked) Brush.verticalGradient(listOf(glass.accent, glass.accent.copy(alpha = 0.75f))) else Brush.verticalGradient(listOf(Color.White.copy(alpha = 0.1f), Color.White.copy(alpha = 0.1f))))
            .border(1.dp, Color.White.copy(alpha = if (checked) 0.3f else 0.16f), CircleShape)) {
            Box(Modifier.offset(x = knob, y = 3.dp).size(15.dp).shadow(2.dp, CircleShape).clip(CircleShape).background(if (checked) glass.canvas else Color.White.copy(alpha = 0.85f)))
        }
    }
}
/** Buttons side by side, wrapping onto the next line. */
@OptIn(ExperimentalLayoutApi::class)
@Composable fun OrbitButtonRow(content: @Composable RowScope.() -> Unit) {
    FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(2.dp), itemVerticalAlignment = Alignment.CenterVertically, content = { content() })
}
