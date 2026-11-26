package com.orbit.app
import android.content.ClipData
import android.content.ClipboardManager
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

/** Code, diffs, logs and JSON (spec §6): mono in an inset, sideways scroll inside the block only, Copy, optional line numbers. Same rules as web `CodeBlock`. */
@Composable
fun CodeBlock(text: String, language: String? = null, lines: Boolean = false, more: Int = 0, modifier: Modifier = Modifier, selectable: Boolean = true) {
    val glass = orbitGlassPalette()
    val context = LocalContext.current
    var copied by remember(text) { mutableStateOf(false) }
    LaunchedEffect(copied) { if (copied) { delay(1500); copied = false } }
    val kind = RichText.codeKind(language)
    val styled = remember(text, kind, lines, glass) { CodeStyling.annotate(text, kind, lines, glass) }
    val shape = RoundedCornerShape(OrbitCardMetrics.controlRadius)
    Column(modifier.fillMaxWidth().clip(shape).background(Color.Black.copy(alpha = 0.28f)).border(1.dp, Color.White.copy(alpha = 0.08f), shape)) {
        Row(Modifier.fillMaxWidth().padding(start = 12.dp, end = 4.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text((language ?: "").uppercase(), Modifier.weight(1f), fontFamily = orbitMono, fontSize = 9.sp, letterSpacing = 1.sp, color = glass.muted, maxLines = 1)
            OrbitButton(onClick = {
                runCatching { context.getSystemService(ClipboardManager::class.java)?.setPrimaryClip(ClipData.newPlainText("Orbit code", text)); copied = true }
            }, kind = OrbitButtonKind.Quiet, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 3.dp), voiceLabel = if (copied) RichText.label("copied") else RichText.label("copy")) { Text(if (copied) RichText.label("copied") else RichText.label("copy"), fontSize = 11.sp) }
        }
        val body: @Composable () -> Unit = {
            Text(styled, Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 10.dp), fontFamily = orbitMono, fontSize = 12.sp, lineHeight = 18.6.sp, color = glass.ink, softWrap = false)
        }
        if (selectable) SelectionContainer { body() } else body()
        if (more > 0) Text(RichText.label("moreLines").replace("{count}", more.toString()), Modifier.padding(horizontal = 12.dp, vertical = 6.dp), fontSize = 11.sp, color = glass.muted)
    }
}

/** Per-language colouring of a code block (diff added/removed/hunk rows, JSON tokens). Ported from web `CodeBlock` and `jsonLine`. */
object CodeStyling {
    private val JSON = Regex("(\"(?:\\\\.|[^\"\\\\])*\")(\\s*:)?|\\b(true|false|null)\\b|(-?\\d+(?:\\.\\d+)?(?:[eE][+-]?\\d+)?)")
    fun rows(text: String): List<String> = text.replace(Regex("\n$"), "").split('\n')
    fun annotate(text: String, kind: String, lines: Boolean, glass: OrbitGlassPalette): AnnotatedString = buildAnnotatedString {
        val rows = rows(text)
        val width = maxOf(3, rows.size.toString().length)
        rows.forEachIndexed { index, row ->
            if (lines) withStyle(SpanStyle(color = glass.muted.copy(alpha = 0.6f))) { append((index + 1).toString().padStart(width) + "  ") }
            when {
                kind == "diff" && row.startsWith("+") && !row.startsWith("+++") -> withStyle(SpanStyle(color = glass.ok, background = glass.ok.copy(alpha = 0.12f))) { append(row) }
                kind == "diff" && row.startsWith("-") && !row.startsWith("---") -> withStyle(SpanStyle(color = glass.alert, background = glass.alert.copy(alpha = 0.12f))) { append(row) }
                kind == "diff" && row.startsWith("@@") -> withStyle(SpanStyle(color = glass.muted)) { append(row) }
                kind == "json" -> json(row, glass)
                else -> append(row)
            }
            if (index < rows.size - 1) append('\n')
        }
    }
    private fun AnnotatedString.Builder.json(line: String, glass: OrbitGlassPalette) {
        var last = 0
        for (match in JSON.findAll(line)) {
            if (match.range.first > last) append(line.substring(last, match.range.first))
            val string = match.groups[1]?.value
            when {
                string != null -> { withStyle(SpanStyle(color = if (match.groups[2] != null) glass.ink else glass.accent)) { append(string) }; match.groups[2]?.value?.let { append(it) } }
                match.groups[3] != null -> withStyle(SpanStyle(color = glass.muted)) { append(match.value) }
                else -> withStyle(SpanStyle(color = glass.warm)) { append(match.value) }
            }
            last = match.range.last + 1
        }
        if (last < line.length) append(line.substring(last))
    }
}
