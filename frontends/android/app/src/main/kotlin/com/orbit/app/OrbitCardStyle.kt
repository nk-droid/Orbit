package com.orbit.app

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.Text
import androidx.compose.material3.minimumInteractiveComponentSize
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Card design system, the Android counterpart of macOS `OrbitCardStyle.swift` (tokens from `shared/design/glass.json`
 * through [orbitGlassPalette]): a translucent glass shell, one set of controls (buttons, checkboxes, fields), inset
 * groups and badges, so every card looks the same. Card content picks a role (`kind = OrbitButtonKind.Primary`) only
 * when an action is the main one.
 *
 * Blur: Compose's `Modifier.blur` blurs the composable's own content, not what is behind it, and there is no
 * backdrop-blur API at minSdk 26. The shell is therefore a translucent tint over the stage backdrop on every API
 * level, with a solid surface when the user asks for high-contrast text ([orbitSolidSurfaces]).
 */
object OrbitCardMetrics {
    val radius = 18.dp
    val insetRadius = 12.dp
    val controlRadius = 9.dp
    val fieldRadius = 10.dp
}

/** Forces solid card surfaces (previews, tests, or a future in-app setting). */
val LocalOrbitSolidSurfaces = compositionLocalOf { false }

/** Android has no public "reduce transparency" switch; high-contrast text is the closest signal. */
@Composable fun orbitSolidSurfaces(): Boolean {
    val context = LocalContext.current
    val forced = LocalOrbitSolidSurfaces.current
    return remember(context, forced) { forced || runCatching { android.provider.Settings.Secure.getInt(context.contentResolver, "high_text_contrast_enabled", 0) == 1 }.getOrDefault(false) }
}

/** The card's glass: translucent, lit from the top edge, tinted by the card's state colour. */
@Composable fun Modifier.orbitCardShell(tone: Color, lifted: Boolean = false): Modifier {
    val glass = orbitGlassPalette(); val solid = orbitSolidSurfaces()
    val shape = RoundedCornerShape(OrbitCardMetrics.radius)
    val highlight = if (solid) 0.5f else 0.2f
    return this
        .shadow(if (lifted) 34.dp else 26.dp, shape, clip = false, ambientColor = Color.Black.copy(alpha = if (lifted) 0.5f else 0.34f), spotColor = Color.Black.copy(alpha = if (lifted) 0.5f else 0.34f))
        .clip(shape)
        // Android has no backdrop blur, so a see-through card shows the text of the cards behind it when they overlap on a
        // phone. The glass is a near-opaque tint between canvas and surface; the highlight and border keep the glass look.
        .background(if (solid) glass.surface else lerp(glass.canvas, glass.surface, 0.55f).copy(alpha = CARD_GLASS_ALPHA))
        .then(if (solid) Modifier else Modifier.background(Brush.verticalGradient(listOf(Color.White.copy(alpha = 0.06f), Color.Transparent, tone.copy(alpha = 0.04f)))))
        .border(1.dp, Brush.linearGradient(listOf(Color.White.copy(alpha = highlight), Color.White.copy(alpha = 0.05f), tone.copy(alpha = 0.28f)), start = Offset.Zero, end = Offset.Infinite), shape)
        .drawWithContent {  // a thin specular line along the top edge, coloured by state
            drawContent()
            val inset = 28.dp.toPx()
            if (size.width > inset * 2) drawLine(Brush.horizontalGradient(listOf(Color.Transparent, tone.copy(alpha = 0.55f), Color.Transparent), startX = inset, endX = size.width - inset), Offset(inset, 0.5f), Offset(size.width - inset, 0.5f), 1.dp.toPx())
        }
}

// MARK: - Header

/** A 1dp line that fades out at both ends (header separator). */
@Composable fun OrbitCardDivider(modifier: Modifier = Modifier) {
    val glass = orbitGlassPalette()
    Box(modifier.fillMaxWidth().height(1.dp).background(Brush.horizontalGradient(listOf(Color.Transparent, glass.muted.copy(alpha = 0.3f), Color.Transparent))))
}

/** Icon tile in the card header: tone gradient fill, tone border. */
@Composable fun OrbitIconTile(glyph: String, tone: Color, modifier: Modifier = Modifier) {
    val shape = RoundedCornerShape(OrbitCardMetrics.controlRadius)
    Text(glyph, modifier.size(32.dp).clip(shape).background(Brush.verticalGradient(listOf(tone.copy(alpha = 0.2f), tone.copy(alpha = 0.06f))))
        .border(1.dp, tone.copy(alpha = 0.35f), shape).wrapContentSize(), color = tone, fontFamily = orbitMono, fontSize = 13.sp, maxLines = 1)
}

/** Round window-style control in a card header (maximize, minimize, close). The 48dp touch target comes from the padding. */
@Composable fun OrbitHeaderButton(glyph: String, description: String, onClick: () -> Unit, modifier: Modifier = Modifier, voiceLabel: String? = description) {
    val latestClick by rememberUpdatedState(onClick)
    VoiceControlEntry(voiceLabel) { latestClick() }
    val glass = orbitGlassPalette()
    val source = remember { MutableInteractionSource() }
    val pressed by source.collectIsPressedAsState()
    Box(modifier.minimumInteractiveComponentSize().size(34.dp).clip(CircleShape).background(Color.White.copy(alpha = if (pressed) 0.14f else 0f))
        .clickable(source, null, role = Role.Button, onClickLabel = description, onClick = onClick), contentAlignment = Alignment.Center) {
        Text(glyph, fontSize = 16.sp, color = glass.muted)
    }
}

/** The whole header row; the three controls go in [controls]. */
@Composable fun OrbitCardHeader(glyph: String, eyebrow: String, title: String, tone: Color, attention: Boolean, controls: @Composable RowScope.() -> Unit) {
    val glass = orbitGlassPalette()
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 6.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        OrbitIconTile(glyph, tone)
        Spacer(Modifier.width(11.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(eyebrow, fontFamily = orbitMono, fontSize = 9.sp, letterSpacing = 1.2.sp, color = glass.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(title, fontFamily = orbitDisplay, fontSize = 15.sp, fontWeight = FontWeight.Medium, color = glass.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (attention) { Spacer(Modifier.width(6.dp)); OrbitBadge("Needs you", glass.warm); Spacer(Modifier.width(2.dp)) }
        controls()
    }
}

// MARK: - Buttons

enum class OrbitButtonKind { Secondary, Primary, Destructive, Quiet }

/** Capsule button for card content. Replaces Material's Button, OutlinedButton and TextButton inside cards. */
@Composable fun OrbitButton(onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true, kind: OrbitButtonKind = OrbitButtonKind.Secondary,
                            contentPadding: PaddingValues = PaddingValues(horizontal = 16.dp, vertical = 8.dp), voiceLabel: String? = null, content: @Composable RowScope.() -> Unit) {
    // Named by voice or typing (settings.json controls) while shown and enabled; null = not voice-controllable.
    val latestClick by rememberUpdatedState(onClick)
    VoiceControlEntry(voiceLabel, enabled) { latestClick() }
    val glass = orbitGlassPalette()
    val source = remember { MutableInteractionSource() }
    val pressed by source.collectIsPressedAsState()
    val scale by animateFloatAsState(if (pressed && enabled) 0.97f else 1f, tween(120), label = "button press")
    val shape = CircleShape
    val (foreground, border) = when (kind) {
        OrbitButtonKind.Primary -> glass.canvas to Color.White.copy(alpha = 0.35f)
        OrbitButtonKind.Destructive -> glass.alert to glass.alert.copy(alpha = 0.4f)
        OrbitButtonKind.Quiet -> glass.muted to Color.Transparent
        OrbitButtonKind.Secondary -> glass.ink to Color.White.copy(alpha = 0.12f)
    }
    val fill = when (kind) {
        OrbitButtonKind.Primary -> Modifier.background(Brush.verticalGradient(listOf(glass.accent, glass.accent.copy(alpha = 0.78f))), shape)
        OrbitButtonKind.Destructive -> Modifier.background(glass.alert.copy(alpha = 0.12f), shape)
        OrbitButtonKind.Quiet -> Modifier
        OrbitButtonKind.Secondary -> Modifier.background(Color.White.copy(alpha = if (pressed) 0.1f else 0.06f), shape)
    }
    Box(Modifier.minimumInteractiveComponentSize().then(modifier).graphicsLayer { scaleX = scale; scaleY = scale; alpha = if (enabled) 1f else 0.42f }
        .clip(shape).then(fill).border(1.dp, border, shape).clickable(source, null, enabled = enabled, role = Role.Button, onClick = onClick), contentAlignment = Alignment.Center) {
        CompositionLocalProvider(LocalContentColor provides foreground) {
            ProvideTextStyle(TextStyle(fontFamily = orbitBody, fontSize = 13.sp, fontWeight = if (kind == OrbitButtonKind.Primary) FontWeight.SemiBold else FontWeight.Medium, letterSpacing = 0.sp)) {
                Row(Modifier.padding(contentPadding), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center, content = content)
            }
        }
    }
}

/** Round icon-only button with arbitrary [content] (glyph, avatar, mic). The touch target stays at least 48dp; [size] is the visible circle. */
@Composable fun OrbitIconButton(onClick: () -> Unit, description: String, modifier: Modifier = Modifier, enabled: Boolean = true, kind: OrbitButtonKind = OrbitButtonKind.Quiet,
                                size: Dp = 40.dp, voiceLabel: String? = description, content: @Composable BoxScope.() -> Unit) {
    // Named by its description; pass voiceLabel = null to keep a control (Send message) off the voice list.
    val latestClick by rememberUpdatedState(onClick)
    VoiceControlEntry(voiceLabel, enabled) { latestClick() }
    val glass = orbitGlassPalette()
    val source = remember { MutableInteractionSource() }
    val pressed by source.collectIsPressedAsState()
    val primary = kind == OrbitButtonKind.Primary
    val foreground = if (primary) glass.canvas else glass.ink
    Box(modifier.minimumInteractiveComponentSize().graphicsLayer { alpha = if (enabled) 1f else 0.42f }, contentAlignment = Alignment.Center) {
        Box(Modifier.size(size).clip(CircleShape)
            .then(if (primary) Modifier.background(Brush.verticalGradient(listOf(glass.accent, glass.accent.copy(alpha = 0.78f)))).border(1.dp, Color.White.copy(alpha = 0.35f), CircleShape) else Modifier.background(Color.White.copy(alpha = if (pressed) 0.14f else 0f)))
            .clickable(source, null, enabled = enabled, role = Role.Button, onClickLabel = description, onClick = onClick), contentAlignment = Alignment.Center) {
            CompositionLocalProvider(LocalContentColor provides foreground) { content() }
        }
    }
}
// MARK: - Checkboxes and fields

/** Rounded 18dp box: accent fill with a dark check when on, white 5% fill and 22% border when off. The label is the caller's sibling text. */
@Composable fun OrbitCheckbox(checked: Boolean, onCheckedChange: ((Boolean) -> Unit)?, modifier: Modifier = Modifier, enabled: Boolean = true, voiceLabel: String? = null) {
    val latestChange by rememberUpdatedState(onCheckedChange)
    VoiceControlEntry(if (onCheckedChange == null) null else voiceLabel, enabled, "toggle", checked) { value -> if (value != null) latestChange?.invoke(value) }
    val glass = orbitGlassPalette()
    val shape = RoundedCornerShape(5.dp)
    Box(modifier.minimumInteractiveComponentSize().graphicsLayer { alpha = if (enabled) 1f else 0.42f }
        .then(if (onCheckedChange != null) Modifier.toggleable(value = checked, enabled = enabled, role = Role.Checkbox, onValueChange = onCheckedChange) else Modifier), contentAlignment = Alignment.Center) {
        Box(Modifier.size(18.dp).clip(shape).background(if (checked) glass.accent else Color.White.copy(alpha = 0.05f)).border(1.dp, Color.White.copy(alpha = if (checked) 0.3f else 0.22f), shape), contentAlignment = Alignment.Center) {
            if (checked) Text("✓", color = glass.canvas, fontSize = 12.sp, fontWeight = FontWeight.Bold, maxLines = 1)
        }
    }
}

/** Dark-glass text field (black 28%, white 12% border, 10dp radius, accent border when focused). */
@Composable fun OrbitTextField(value: String, onValueChange: (String) -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true, label: @Composable (() -> Unit)? = null,
                               visualTransformation: VisualTransformation = VisualTransformation.None, keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
                               keyboardActions: KeyboardActions = KeyboardActions.Default, singleLine: Boolean = false) {
    val glass = orbitGlassPalette()
    val fill = Color.Black.copy(alpha = 0.28f)
    OutlinedTextField(value, onValueChange, modifier, enabled = enabled, textStyle = TextStyle(fontFamily = orbitBody, fontSize = 14.sp, color = glass.ink), label = label,
        visualTransformation = visualTransformation, keyboardOptions = keyboardOptions, keyboardActions = keyboardActions, singleLine = singleLine, shape = RoundedCornerShape(OrbitCardMetrics.fieldRadius),
        colors = OutlinedTextFieldDefaults.colors(focusedContainerColor = fill, unfocusedContainerColor = fill, disabledContainerColor = fill.copy(alpha = 0.15f),
            focusedBorderColor = glass.accent, unfocusedBorderColor = Color.White.copy(alpha = 0.12f), disabledBorderColor = Color.White.copy(alpha = 0.06f),
            focusedTextColor = glass.ink, unfocusedTextColor = glass.ink, disabledTextColor = glass.muted, focusedLabelColor = glass.accent, unfocusedLabelColor = glass.muted, cursorColor = glass.accent))
}

// MARK: - Sections, badges, hints

/** A grouped inset inside a card (one account, one notice, one change). [tone] tints it (selected account, notice). */
@Composable fun Modifier.orbitInset(tone: Color? = null): Modifier {
    val shape = RoundedCornerShape(OrbitCardMetrics.insetRadius)
    return fillMaxWidth().clip(shape).background((tone ?: Color.White).copy(alpha = if (tone == null) 0.04f else 0.08f)).border(1.dp, (tone ?: Color.White).copy(alpha = if (tone == null) 0.08f else 0.25f), shape).padding(14.dp)
}

/** Small uppercase mono capsule: tone 12% fill, 30% border, tone text. */
@Composable fun OrbitBadge(text: String, tone: Color = orbitGlassPalette().accent, modifier: Modifier = Modifier) {
    Text(text.uppercase(), modifier.clip(CircleShape).background(tone.copy(alpha = 0.12f)).border(1.dp, tone.copy(alpha = 0.3f), CircleShape).padding(horizontal = 7.dp, vertical = 3.dp),
        fontFamily = orbitMono, fontSize = 9.sp, letterSpacing = 0.8.sp, color = tone, maxLines = 1)
}

/** Small secondary text for hints and notes in cards. */
@Composable fun OrbitHint(text: String, modifier: Modifier = Modifier, error: Boolean = false) {
    val glass = orbitGlassPalette()
    Text(text, modifier, fontFamily = orbitBody, fontSize = 12.sp, color = if (error) glass.alert else glass.muted)
}

/** Chip on the In background shelf and the undo notice container. */
@Composable fun Modifier.orbitShelfChip(tone: Color? = null): Modifier {
    val glass = orbitGlassPalette(); val shape = CircleShape
    return clip(shape).background((tone ?: Color.White).copy(alpha = if (tone == null) 0.06f else 0.12f), shape).border(BorderStroke(1.dp, (tone ?: Color.White).copy(alpha = if (tone == null) 0.12f else 0.35f)), shape)
}

@Composable fun orbitRadioColors(): androidx.compose.material3.RadioButtonColors {
    val glass = orbitGlassPalette()
    return androidx.compose.material3.RadioButtonDefaults.colors(selectedColor = glass.accent, unselectedColor = glass.muted, disabledSelectedColor = glass.accent.copy(alpha = 0.4f), disabledUnselectedColor = glass.muted.copy(alpha = 0.4f))
}
/** Card opacity on Android (no backdrop blur): high enough that overlapping cards never show each other's text. */
const val CARD_GLASS_ALPHA = 1f
