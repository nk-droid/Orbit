package com.orbit.app
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.*
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.serialization.json.JsonElement

/**
 * Compose renderer for the rich text tree (spec §6), the Android counterpart of web `RichText.tsx`. Only the tree is drawn:
 * no HTML, no web view, no styles from content, nothing loaded from the network (image blocks are chips that say so).
 * Links open through `open`, which opens only URLs that pass [RichText.safeUrl]. [RichTextPlan] lists what is drawn here.
 */
typealias RichOpen = (String) -> Unit

/** Opens a link that passes the safe-URL check with a plain ACTION_VIEW; [stopVoice] runs first where cards stop the voice session before leaving the app. */
@Composable fun rememberRichOpen(stopVoice: (() -> Unit)? = null): RichOpen {
    val context = LocalContext.current
    val stop = rememberUpdatedState(stopVoice)
    return remember(context) { { url: String ->
        RichText.safeUrl(url)?.let { safe ->
            stop.value?.invoke()
            runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
        }
        Unit
    } }
}

/** Builds the AnnotatedString for a run of inlines; links are `LinkAnnotation.Clickable` routed to [open]. */
private class AnnotatedSink(private val builder: AnnotatedString.Builder, private val glass: OrbitGlassPalette, private val open: RichOpen) : InlineSink {
    private val codeStyle = SpanStyle(fontFamily = orbitMono, fontSize = 12.sp, background = Color.White.copy(alpha = 0.07f))
    override fun text(t: String, marks: List<String>) {
        val style = marks.fold(SpanStyle()) { style, mark -> style.merge(when (mark) {
            "bold" -> SpanStyle(fontWeight = FontWeight.Bold)
            "italic" -> SpanStyle(fontStyle = FontStyle.Italic)
            "strike" -> SpanStyle(textDecoration = TextDecoration.LineThrough, color = glass.muted)
            "underline" -> SpanStyle(textDecoration = TextDecoration.Underline)
            "code" -> codeStyle
            else -> SpanStyle()
        }) }
        builder.withStyle(style) { append(t) }
    }
    override fun lineBreak() { builder.append('\n') }
    override fun mention(kind: String, label: String) {
        builder.withStyle(SpanStyle(color = if (kind == "date") glass.muted else glass.ink, background = Color.White.copy(alpha = 0.08f), fontSize = 12.sp)) { append(label) }
    }
    override fun beginLink(url: String) {
        builder.pushLink(LinkAnnotation.Clickable(url, TextLinkStyles(SpanStyle(color = glass.accent, textDecoration = TextDecoration.Underline))) { open(url) })
    }
    override fun endLink(url: String, mismatchHost: String?) {
        builder.pop()
        if (mismatchHost != null) builder.withStyle(SpanStyle(color = glass.muted, fontSize = 11.sp)) { append(" ($mismatchHost)") }
    }
}
/** The styled text for inlines; shared by every block that holds text. */
fun richInlines(items: List<RtInline>, glass: OrbitGlassPalette, open: RichOpen): AnnotatedString = buildAnnotatedString { RichInlines.walk(items, AnnotatedSink(this, glass, open)) }

private fun toneColor(tone: String, glass: OrbitGlassPalette) = when (tone) { "warn" -> glass.warm; "alert" -> glass.alert; "ok" -> glass.ok; else -> glass.accent }
private const val MAX_RENDER_DEPTH = 14
private val CELL_WIDTH = 132.dp

@Composable
private fun Blocks(blocks: List<RtBlock>, open: RichOpen, depth: Int, ink: Color, size: TextUnit) {
    if (depth > MAX_RENDER_DEPTH) return
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) { blocks.forEach { BlockView(it, open, depth, ink, size) } }
}
@Composable
private fun InlineText(items: List<RtInline>, open: RichOpen, ink: Color, size: TextUnit, modifier: Modifier = Modifier, weight: FontWeight? = null, display: Boolean = false) {
    val glass = orbitGlassPalette()
    val text = remember(items, glass) { richInlines(items, glass, open) }
    Text(text, modifier, color = ink, fontSize = size, lineHeight = size * 1.5f, fontWeight = weight, fontFamily = if (display) orbitDisplay else orbitBody)
}
@Composable
private fun BlockView(block: RtBlock, open: RichOpen, depth: Int, ink: Color, size: TextUnit) {
    val glass = orbitGlassPalette()
    when (block) {
        is RtHeading -> InlineText(block.inlines, open, glass.ink, when (block.level.coerceIn(1, 3)) { 1 -> 16.sp; 2 -> 14.5.sp; else -> 13.sp }, Modifier.padding(top = 4.dp), FontWeight.Medium, display = true)
        is RtParagraph -> InlineText(block.inlines, open, ink, size)
        is RtList -> Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
            block.items.forEachIndexed { index, item ->
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (item.checked != null) {
                        // A read-only box: it shows the state in the content and never toggles.
                        val shape = RoundedCornerShape(4.dp)
                        Box(Modifier.padding(top = 2.dp).size(16.dp).clip(shape).background(if (item.checked) glass.accent else Color.White.copy(alpha = 0.05f))
                            .border(1.dp, Color.White.copy(alpha = if (item.checked) 0.3f else 0.22f), shape).semantics { contentDescription = if (item.checked) "Done" else "Not done" }, contentAlignment = Alignment.Center) {
                            if (item.checked) Text("✓", color = glass.canvas, fontSize = 11.sp, fontWeight = FontWeight.Bold, maxLines = 1)
                        }
                    } else Text(if (block.ordered) "${(block.start ?: 1) + index}." else "•", Modifier.widthIn(min = 16.dp), color = glass.muted, fontSize = size, lineHeight = size * 1.5f)
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) { item.blocks.forEach { BlockView(it, open, depth + 1, ink, size) } }
                }
            }
        }
        is RtQuote -> Row(Modifier.height(IntrinsicSize.Min)) {
            Box(Modifier.width(2.dp).fillMaxHeight().background(glass.accent.copy(alpha = 0.4f)))
            Spacer(Modifier.width(10.dp))
            Blocks(block.blocks, open, depth + 1, glass.muted, size)
        }
        is RtCallout -> {
            val tone = toneColor(block.tone, glass)
            val shape = RoundedCornerShape(OrbitCardMetrics.insetRadius)
            Row(Modifier.fillMaxWidth().clip(shape).background(tone.copy(alpha = 0.08f)).border(1.dp, tone.copy(alpha = 0.24f), shape).padding(10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(when (block.tone) { "alert" -> "!"; "warn" -> "△"; "ok" -> "✓"; else -> "i" }, Modifier.padding(top = 1.dp).size(18.dp).clip(CircleShape).background(tone.copy(alpha = 0.18f)).wrapContentSize(), color = tone, fontFamily = orbitMono, fontSize = 10.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                Column(Modifier.weight(1f)) { Blocks(block.blocks, open, depth + 1, ink, size) }
            }
        }
        is RtDetails -> {
            var shown by remember(block) { mutableStateOf(false) }
            val shape = RoundedCornerShape(OrbitCardMetrics.insetRadius)
            Column(Modifier.fillMaxWidth().clip(shape).background(Color.White.copy(alpha = 0.03f)).border(1.dp, Color.White.copy(alpha = 0.07f), shape)) {
                Row(Modifier.fillMaxWidth().clickable(role = Role.Button, onClickLabel = if (shown) "Collapse" else "Expand") { shown = !shown }.padding(horizontal = 12.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(if (shown) "⌄" else "›", color = glass.muted, fontSize = 12.sp); Spacer(Modifier.width(8.dp))
                    InlineText(block.summary, open, glass.muted, 12.sp)
                }
                if (shown) Box(Modifier.padding(start = 12.dp, end = 12.dp, bottom = 10.dp)) { Blocks(block.blocks, open, depth + 1, ink, size) }
            }
        }
        is RtCode -> CodeBlock(block.text, block.language, block.lines == true, selectable = false)
        is RtTable -> {
            val shape = RoundedCornerShape(OrbitCardMetrics.controlRadius)
            val rows = (listOf(block.header).filter { it.isNotEmpty() }.map { it to true }) + block.rows.map { it to false }
            Column(Modifier.fillMaxWidth().clip(shape).border(1.dp, Color.White.copy(alpha = 0.08f), shape).horizontalScroll(rememberScrollState())) {
                rows.forEach { (cells, header) ->
                    Row(Modifier.background(if (header) Color.White.copy(alpha = 0.03f) else Color.Transparent)) {
                        cells.forEachIndexed { column, cell ->
                            val align = when (block.align?.getOrNull(column)) { "center" -> TextAlign.Center; "right" -> TextAlign.End; else -> TextAlign.Start }
                            val text = remember(cell, glass) { richInlines(cell, glass, open) }
                            Text(text, Modifier.width(CELL_WIDTH).padding(horizontal = 10.dp, vertical = 6.dp), color = ink, fontSize = 12.5.sp, fontWeight = if (header) FontWeight.Bold else null, textAlign = align, overflow = TextOverflow.Ellipsis, maxLines = 6)
                        }
                    }
                }
            }
        }
        RtRule -> Box(Modifier.fillMaxWidth().padding(vertical = 4.dp).height(1.dp).background(Brush.horizontalGradient(listOf(Color.White.copy(alpha = 0.02f), Color.White.copy(alpha = 0.12f), Color.White.copy(alpha = 0.02f)))))
        is RtColumns -> Column(verticalArrangement = Arrangement.spacedBy(12.dp)) { block.columns.forEach { Blocks(it, open, depth + 1, ink, size) } }
        is RtRef -> {
            val image = block.kind == "image"
            val label = if (image) "${block.title} · ${RichText.label("imageNotLoaded")}" else block.title
            val icon = when (block.kind) { "page" -> "▤"; "database" -> "▦"; "image" -> "▨"; "embed" -> "◫"; else -> "⎙" }
            val host = if (block.url != null) RichText.linkHost(block.url) else ""
            val url = block.url?.takeIf { !image && RichText.safeUrl(it) != null }
            Row(Modifier.clip(CircleShape).background(Color.White.copy(alpha = 0.04f)).border(1.dp, Color.White.copy(alpha = 0.09f), CircleShape)
                .then(if (url != null) Modifier.clickable(role = Role.Button, onClickLabel = RichText.label("opensHost").replace("{host}", host)) { open(url) } else Modifier).padding(horizontal = 10.dp, vertical = 5.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                Text(icon, color = glass.muted, fontSize = 12.sp)
                Text(RichText.refKind(block.kind).uppercase(), color = glass.muted, fontFamily = orbitMono, fontSize = 8.5.sp, letterSpacing = 1.sp, maxLines = 1)
                Text(label, Modifier.weight(1f, fill = false), color = if (url != null) glass.accent else ink, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (image && host.isNotEmpty()) Text(host, color = glass.muted, fontSize = 11.sp, maxLines = 1)
            }
        }
    }
}

/** A whole document. [moreHint] names where the rest lives ("Open in Notion") when the backend cut it. */
@Composable
fun RichText(doc: RtDoc, modifier: Modifier = Modifier, open: RichOpen = rememberRichOpen(), moreHint: String? = null, ink: Color = orbitGlassPalette().ink, size: TextUnit = 13.sp) {
    val glass = orbitGlassPalette()
    val cut = (doc.truncatedBlocks ?: 0) + if ((doc.truncatedChars ?: 0) > 0) 1 else 0
    SelectionContainer {
        Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Blocks(doc.blocks, open, 0, ink, size)
            if (cut > 0) Text(RichTextPlan.moreText(doc, moreHint), color = glass.muted, fontSize = 11.sp)
        }
    }
}
/** Model-written text (notes, replies) with the light markdown subset. */
@Composable
fun LightText(text: String, modifier: Modifier = Modifier, open: RichOpen = rememberRichOpen(), ink: Color = orbitGlassPalette().ink, size: TextUnit = 13.sp) {
    val doc = remember(text) { RichText.parseLight(text) }
    RichText(doc, modifier, open, ink = ink, size = size)
}
/** Renders `doc` when the backend sent one, otherwise the raw text as before (older backends, plain content). */
@Composable
fun DocOr(doc: JsonElement?, text: String?, modifier: Modifier = Modifier, open: RichOpen = rememberRichOpen(), moreHint: String? = null) {
    val tree = remember(doc) { RichText.docOf(doc) }
    if (tree != null) RichText(tree, modifier, open, moreHint)
    else if (!text.isNullOrEmpty()) SelectionContainer { Text(text, modifier, style = MaterialTheme.typography.bodySmall) }
}
