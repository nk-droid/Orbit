package com.orbit.app
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.ParcelFileDescriptor
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import java.io.File

/** Fetches file previews through the signed-in account's backend. Provided at the root; null when signed out. */
val LocalFilePreviews = staticCompositionLocalOf<WorkspaceStore?> { null }

private fun fileIcon(kind: String) = when (kind) { "image" -> "🖼"; "pdf" -> "📕"; "doc" -> "📄"; else -> "📎" }

/** Header, content and the Open link of one previewed file. Content is fetched when the view appears and only rendered: no logs, no storage beyond the temporary PDF file, no model, memory or sync. */
@Composable fun FilePreviewView(file: GoogleModel.FilePreview, onClose: (() -> Unit)? = null) {
    val glass = orbitGlassPalette(); val context = LocalContext.current; val store = LocalFilePreviews.current
    var state by remember(file.previewId) { mutableStateOf<FileState>(FileState.Loading) }
    LaunchedEffect(file.previewId, store) {
        if (file.kind == "other") { state = FileState.Done(null); return@LaunchedEffect }
        if (store == null) { state = FileState.Failed("Sign in to preview this file."); return@LaunchedEffect }
        state = try { FileState.Done(store.previewContent(file.previewId)) } catch (cancelled: CancellationException) { throw cancelled }
        catch (cause: Exception) { FileState.Failed(Plain.of(cause, "This file can't be previewed. Open it in Google instead.")) }
    }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(fileIcon(file.kind), style = MaterialTheme.typography.titleMedium)
            Column(Modifier.weight(1f)) {
                Text(file.name.ifBlank { "File" }, style = MaterialTheme.typography.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Text(GoogleModel.fileDetail(file), style = MaterialTheme.typography.labelSmall, color = glass.muted)
            }
            if (onClose != null) VoiceControlEntry("Close") { onClose() }
            if (onClose != null) TextButton(onClick = onClose, modifier = Modifier.semantics { contentDescription = "Close preview of ${file.name}" }) { Text("Close") }
        }
        when (val current = state) {
            FileState.Loading -> Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp); Text("Loading preview…", style = MaterialTheme.typography.bodySmall, color = glass.muted)
            }
            is FileState.Failed -> Text(current.message, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            is FileState.Done -> when (val content = current.content) {
                is WorkspaceStore.PreviewContent.Bytes -> if (content.contentType == "application/pdf") PdfPages(content.data) else PreviewImage(content.data)
                is WorkspaceStore.PreviewContent.Doc -> {
                    val doc = remember(content) { runCatching { Json.parseToJsonElement(content.json.opt("doc")?.toString() ?: "") }.getOrNull() }
                    Text("Untrusted file content, shown as text.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
                    DocOr(doc, null)
                    if (content.json.optBoolean("truncated")) Text("Showing the start of the file.", style = MaterialTheme.typography.labelSmall, color = glass.muted)
                }
                null -> Text("Orbit can't preview this type of file here.", style = MaterialTheme.typography.bodySmall, color = glass.muted)
            }
        }
        GoogleModel.viewLink(file.openUrl)?.let { safe ->
            val label = GoogleModel.openLabel(file.source)
            Text("$label ↗", style = MaterialTheme.typography.labelMedium, color = glass.ink, modifier = Modifier.heightIn(min = 48.dp).wrapContentHeight(Alignment.CenterVertically)
                .clickable(role = Role.Button, onClickLabel = label) { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) })
        }
    }
}
private sealed class FileState { object Loading : FileState(); class Done(val content: WorkspaceStore.PreviewContent?) : FileState(); class Failed(val message: String) : FileState() }

@Composable private fun PreviewImage(data: ByteArray) {
    val width = with(LocalDensity.current) { 320.dp.roundToPx() }
    val bitmap by produceState<Bitmap?>(null, data) {
        value = withContext(Dispatchers.Default) {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(data, 0, data.size, bounds)
            var sample = 1; while (bounds.outWidth / (sample * 2) >= width) sample *= 2
            BitmapFactory.decodeByteArray(data, 0, data.size, BitmapFactory.Options().apply { inSampleSize = sample })
        }
    }
    bitmap?.let { Image(it.asImageBitmap(), contentDescription = "File preview", Modifier.fillMaxWidth(), contentScale = ContentScale.FillWidth) }
        ?: Text("This image can't be shown. Open it in Google instead.", style = MaterialTheme.typography.bodySmall)
}

/** PDF pages rendered to bitmaps at the card width on a background dispatcher, in a scrollable box. The bytes live in a cacheDir file that is deleted when the view leaves. */
@Composable private fun PdfPages(data: ByteArray) {
    val context = LocalContext.current
    val holder = remember(data) { PdfHolder(File(context.cacheDir, "orbit-preview-${java.util.UUID.randomUUID()}.pdf")) }
    DisposableEffect(holder) { onDispose { holder.close() } }
    val pages by produceState(-1, holder) { value = withContext(Dispatchers.IO) { runCatching { holder.open(data) }.getOrDefault(0) } }
    when {
        pages < 0 -> CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
        pages == 0 -> Text("This PDF can't be shown. Open it in Google instead.", style = MaterialTheme.typography.bodySmall)
        else -> BoxWithConstraints(Modifier.fillMaxWidth().heightIn(max = 420.dp)) {
            val px = with(LocalDensity.current) { maxWidth.roundToPx() }
            LazyColumn(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                items((0 until pages).toList()) { index ->
                    val bitmap by produceState<Bitmap?>(null, index, px) { value = withContext(Dispatchers.Default) { runCatching { holder.render(index, px) }.getOrNull() } }
                    bitmap?.let { Image(it.asImageBitmap(), contentDescription = "Page ${index + 1} of $pages", Modifier.fillMaxWidth(), contentScale = ContentScale.FillWidth) }
                        ?: Box(Modifier.fillMaxWidth().height(160.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp) }
                }
            }
        }
    }
}
private class PdfHolder(private val file: File) {
    private val lock = Mutex(); private var renderer: PdfRenderer? = null; private var descriptor: ParcelFileDescriptor? = null; private var closed = false
    fun open(data: ByteArray): Int {
        file.writeBytes(data)
        val fd = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
        val r = try { PdfRenderer(fd) } catch (e: Exception) { fd.close(); throw e }
        synchronized(this) { if (closed) { r.close(); fd.close(); file.delete(); return 0 }; descriptor = fd; renderer = r }
        return r.pageCount
    }
    suspend fun render(index: Int, width: Int): Bitmap? = lock.withLock {
        val r = synchronized(this) { renderer } ?: return null
        r.openPage(index).use { page ->
            val w = width.coerceIn(200, 1600); val h = (w.toFloat() * page.height / page.width).toInt().coerceAtLeast(1)
            Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888).also { it.eraseColor(android.graphics.Color.WHITE); page.render(it, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY) }
        }
    }
    fun close() {
        synchronized(this) { closed = true }
        kotlinx.coroutines.runBlocking { lock.withLock { synchronized(this@PdfHolder) { runCatching { renderer?.close() }; runCatching { descriptor?.close() }; renderer = null; descriptor = null } } }
        file.delete()
    }
}

/** Attachment chips for one Gmail message; a tap (never the model) previews one file inline, one at a time. */
@Composable fun MailFileChips(files: List<GoogleModel.MailFile>, connectionId: String?, open: MutableState<Pair<String, GoogleModel.FilePreview?>?>) {
    val glass = orbitGlassPalette(); val store = LocalFilePreviews.current; val scope = rememberCoroutineScope()
    var error by remember { mutableStateOf("") }
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        files.forEach { file ->
            val key = file.messageId + "/" + file.attachmentId
            val label = "Preview ${file.name}"
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("📎", style = MaterialTheme.typography.titleSmall)
                Column(Modifier.weight(1f)) {
                    Text(file.name, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    GoogleModel.sizeText(file.size)?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = glass.muted) }
                }
                val body = GoogleModel.gmailPreviewBody(connectionId, file)
                val togglePreview: () -> Unit = fun() {
                    if (open.value?.first == key) { open.value = null; return }
                    error = ""; open.value = "loading:$key" to null
                    scope.launch {
                        try { open.value = key to store!!.previewFile(body!!) } catch (cancelled: CancellationException) { throw cancelled }
                        catch (cause: Exception) { open.value = null; error = Plain.of(cause, "This file can't be previewed.") }
                    }
                }
                VoiceControlEntry(if (open.value?.first == key) "Hide" else "Preview", store != null && body != null && open.value?.first != "loading:$key") { togglePreview() }
                TextButton(enabled = store != null && body != null && open.value?.first != "loading:$key", modifier = Modifier.semantics { contentDescription = label }, onClick = togglePreview) { Text(if (open.value?.first == key) "Hide" else "Preview") }
            }
            val shown = open.value
            if (shown?.first == key && shown.second != null) FilePreviewView(shown.second!!) { open.value = null }
        }
        if (error.isNotEmpty()) Text(error, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
    }
}
