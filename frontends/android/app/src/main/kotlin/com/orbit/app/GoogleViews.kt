package com.orbit.app
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.*

/** The display view of a succeeded Google read, shown instead of the raw data block (docs: Google read results as cards). All text is untrusted Google content, shown as plain text. */
@Composable fun GoogleViewBody(view: JsonObject) {
    when (GoogleModel.text(view, "kind")) {
        "mail_list" -> MailListCard(view)
        "mail_thread" -> MailThreadCard(view)
        "chat_messages" -> ChatMessagesCard(view)
        "rows" -> GoogleRowsView(view)
        "text" -> GoogleTextView(view)
        "table" -> GoogleTableView(view)
        "file" -> GoogleModel.filePreview(view["preview"])?.let { FilePreviewView(it) }
    }
}
private fun items(value: JsonElement?, key: String) = (value as? JsonObject)?.get(key) as? JsonArray ?: JsonArray(emptyList())
@Composable private fun GoogleOpenButton(url: String?, description: String) {
    val context = LocalContext.current; val safe = GoogleModel.viewLink(url) ?: return
    OrbitIconButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, description = description, size = 40.dp,
        modifier = Modifier.semantics { contentDescription = description }) { Text("↗", style = MaterialTheme.typography.titleSmall) }
}
@Composable private fun GoogleRowsView(view: JsonObject) {
    val glass = orbitGlassPalette()
    Column(Modifier.fillMaxWidth()) {
        items(view, "rows").forEachIndexed { index, row ->
            if (index > 0) HorizontalDivider(color = glass.muted.copy(alpha = 0.25f))
            val title = GoogleModel.text(row, "title").orEmpty()
            val safe = GoogleModel.viewLink(GoogleModel.text(row, "url")); val context = LocalContext.current
            val open = if (safe == null) Modifier else Modifier.heightIn(min = 48.dp).clickable(role = androidx.compose.ui.semantics.Role.Button, onClickLabel = "Open $title") { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
            Row(Modifier.fillMaxWidth().then(open).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(title, style = MaterialTheme.typography.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    GoogleModel.text(row, "detail")?.takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = glass.muted) }
                    GoogleModel.text(row, "meta")?.takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = glass.muted, maxLines = 2, overflow = TextOverflow.Ellipsis) }
                }
            }
        }
        if (items(view, "rows").isEmpty()) Text(GoogleModel.emptyText(view, "Nothing to show."), style = MaterialTheme.typography.bodySmall, color = glass.muted)
        if ((view["truncated"] as? JsonPrimitive)?.booleanOrNull == true) Text("Showing the first 50.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) { GoogleOpenButton(GoogleModel.text(view, "url"), "Open in Google") }
    }
}
@Composable private fun GoogleTextView(view: JsonObject) {
    val glass = orbitGlassPalette()
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        SelectionContainer { Text(GoogleModel.text(view, "text").orEmpty(), style = MaterialTheme.typography.bodySmall) }
        if ((view["truncated"] as? JsonPrimitive)?.booleanOrNull == true) Text("Showing the start of the document.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
        Row(verticalAlignment = Alignment.CenterVertically) {
            GoogleOpenButton(GoogleModel.text(view, "url"), (GoogleModel.text(view, "linkLabel") ?: "").ifBlank { "Open in Google Docs" })
            if (GoogleModel.viewLink(GoogleModel.text(view, "url")) != null) Text((GoogleModel.text(view, "linkLabel") ?: "").ifBlank { "Open in Google Docs" }, style = MaterialTheme.typography.labelMedium)
        }
    }
}
@Composable private fun GoogleTableView(view: JsonObject) {
    val glass = orbitGlassPalette()
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        // The grid scrolls sideways inside the card, so a wide sheet never widens the card past its slot.
        Column(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())) {
            items(view, "rows").forEachIndexed { index, row ->
                Row {
                    (row as? JsonArray)?.forEach { cell ->
                        Text((cell as? JsonPrimitive)?.contentOrNull.orEmpty(), Modifier.width(112.dp).padding(horizontal = 4.dp, vertical = 3.dp),
                            style = MaterialTheme.typography.labelSmall, fontWeight = if (index == 0) FontWeight.SemiBold else FontWeight.Normal, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                }
                if (index == 0) HorizontalDivider(color = glass.muted.copy(alpha = 0.4f))
            }
        }
        if ((view["truncated"] as? JsonPrimitive)?.booleanOrNull == true) Text("Showing the first 50 rows and 12 columns.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
    }
}
