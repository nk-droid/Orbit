package com.orbit.app
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.*
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
/** GitHub cards (spec §9). Wording comes from github-intents.json `labels`, in the same order as the web cards. */
private fun L(key: String) = GitHubModel.label(key)
private val pretty = Json { prettyPrint = true }
private fun text(value: JsonElement?, key: String) = GitHubModel.text(value, key)
/** Open in GitHub: a plain ACTION_VIEW on a link that passed [GitHubModel.safeGitHubURL]; no package is forced. */
@Composable
private fun OpenInGitHub(url: String?, stopVoice: () -> Unit, label: String = L("openInGithub")) {
    val context = LocalContext.current
    val safe = GitHubModel.safeGitHubURL(url) ?: return
    OrbitButton(onClick = { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, voiceLabel = label) { Text(label) }
}
@Composable
private fun Details(title: String, body: String, open: Boolean = false, language: String? = null) {
    var shown by remember(title, open) { mutableStateOf(open) }
    OrbitButton(onClick = { shown = !shown }, voiceLabel = (if (shown) "▾ " else "▸ ") + title) { Text((if (shown) "▾ " else "▸ ") + title) }
    if (shown) { if (language != null) CodeBlock(body, language) else SelectionContainer { Text(body, style = MaterialTheme.typography.bodySmall) } }
}
@Composable
fun GitHubAccountsCard(store: GitHubStore, stopVoice: () -> Unit) {
    val context = LocalContext.current
    var labels by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var readOnly by remember { mutableStateOf(false) }
    val disclosure = GitHubModel.obj(store.status, "disclosure")
    // Refresh when the card appears and when the app returns to the foreground.
    LaunchedEffect(Unit) { store.refreshStatus() }
    OnForeground { store.refreshStatus() }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(text(store.status, "message") ?: "Loading GitHub connection status…", style = MaterialTheme.typography.bodySmall)
        if (disclosure != null && !GitHubModel.flag(disclosure, "accepted") && store.configured) Column(Modifier.orbitInset(orbitGlassPalette().accent), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(text(disclosure, "title") ?: "", style = MaterialTheme.typography.titleSmall); Text(text(disclosure, "text") ?: "", style = MaterialTheme.typography.bodySmall)
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy, onClick = { store.acceptDisclosure() }, voiceLabel = text(disclosure, "accept") ?: "") { Text(text(disclosure, "accept") ?: "") }
        }
        Text(L("intro"), style = MaterialTheme.typography.labelSmall)
        store.connections.forEach { row ->
            val id = text(row, "id") ?: return@forEach
            key(id) {
                val connected = text(row, "status") == "connected"
                val current = labels[id] ?: text(row, "label") ?: ""
                val installations = row["installations"] as? JsonArray
                Column(Modifier.orbitInset(if (store.selected == id) orbitGlassPalette().accent else null), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    RadioButton(store.selected == id, { store.selected = id }, enabled = connected, colors = orbitRadioColors()); Text(text(row, "label") ?: "", style = MaterialTheme.typography.titleSmall)
                }
                Text("@" + (text(row, "login") ?: ""), style = MaterialTheme.typography.bodySmall)
                if (text(row, "status") == "reconnect_required") Text(L("reconnectNote"), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                if (installations != null) Text(
                    if (installations.isEmpty()) L("noInstallations") else "${L("installations")}: " + installations.joinToString(", ") { item -> "${text(item, "account") ?: ""} (${if (text(item, "repositorySelection") == "all") "all repositories" else "selected repositories"})" },
                    style = MaterialTheme.typography.labelSmall)
                OrbitDisclosure("Manage") {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        OrbitCheckbox(GitHubModel.flag(row, "readOnly"), { store.setReadOnly(id, it) }, enabled = !store.busy, voiceLabel = L("readOnly")); Text(L("readOnly"), style = MaterialTheme.typography.bodySmall)
                    }
                    OrbitTextField(value = current, onValueChange = { labels = labels + (id to TextRules.take(it, 80)) }, label = { Text(L("labelPlaceholder")) }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                    Row {
                        OrbitButton(enabled = !store.busy && current.isNotBlank(), onClick = { store.rename(id, current) }, voiceLabel = L("saveLabel")) { Text(L("saveLabel")) }
                        OrbitButton(enabled = !store.busy, onClick = { store.connect(connectionId = id) }, voiceLabel = L("reconnect")) { Text(L("reconnect")) }
                        OrbitButton(kind = OrbitButtonKind.Destructive, enabled = !store.busy, onClick = { store.disconnect(id) }, voiceLabel = L("disconnect")) { Text(L("disconnect")) }
                    }
                    OpenInGitHub(text(store.status, "installUrl"), stopVoice, L("installMore"))
                }
                }
            }
        }
        Column(Modifier.orbitInset(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) { OrbitCheckbox(readOnly, { readOnly = it }, voiceLabel = L("readOnly")); Text(L("readOnly"), style = MaterialTheme.typography.bodySmall) }
        Row {
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = store.configured && !store.busy && (disclosure == null || GitHubModel.flag(disclosure, "accepted")), onClick = { store.connect(readOnly = readOnly) }, voiceLabel = L("connect")) { Text(L("connect")) }
        }
        }
        GitHubModel.safeAuthorizationURL(store.authorizationUrl.ifEmpty { null })?.let { url ->
            OrbitButton(kind = OrbitButtonKind.Primary, onClick = { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, voiceLabel = L("continue")) { Text(L("continue")) }
            Text(L("continueHint"), style = MaterialTheme.typography.labelSmall)
        }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    }
}
private fun visibility(value: String?) = GitHubModel.label("visibility", value ?: "unknown") ?: value ?: GitHubModel.label("visibility", "unknown") ?: ""
@Composable
fun GitHubReviewCard(row: JsonObject, store: GitHubStore, stopVoice: () -> Unit) {
    val id = text(row, "id") ?: ""
    var typed by remember(id) { mutableStateOf("") }
    val preview = GitHubModel.obj(row, "preview")
    val status = text(row, "status") ?: ""
    val tier = text(row, "tier") ?: ""
    val prompt = L("typedPrompt").replace("{text}", text(row, "confirmationText") ?: "")
    val ready = GitHubModel.typedMatches(row, typed)
    val pull = GitHubModel.obj(preview, "pull"); val target = GitHubModel.obj(preview, "target")
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("GitHub · ${text(row, "label") ?: ""} · @${text(row, "account") ?: ""}", style = MaterialTheme.typography.labelSmall)
        Text((text(preview, "repo") ?: text(row, "repo") ?: "GitHub") + " · " + visibility(text(preview, "visibility")), style = MaterialTheme.typography.titleSmall)
        Text(text(preview, "summary") ?: "", style = MaterialTheme.typography.titleSmall)
        Text((GitHubModel.label("tiers", tier) ?: tier) + " · " + (GitHubModel.label("status", status) ?: status.replace('_', ' ')), style = MaterialTheme.typography.labelMedium)
        if (target != null) Column {
            Text("#${text(target, "number") ?: ""} ${text(target, "title") ?: ""} · ${text(target, "state") ?: ""}", style = MaterialTheme.typography.bodyMedium)
            OpenInGitHub(text(target, "url"), stopVoice)
        }
        if (pull != null) {
            val checks = GitHubModel.obj(pull, "checks")
            val state = text(pull, "mergeableState")?.takeIf { it.isNotEmpty() } ?: if ((pull["mergeable"] as? JsonPrimitive)?.booleanOrNull == false) "not mergeable" else "mergeable"
            Column {
                Text("#${text(pull, "number") ?: ""} ${text(pull, "title") ?: ""}", style = MaterialTheme.typography.bodyMedium)
                Text("${text(pull, "headRef") ?: ""} → ${text(pull, "baseRef") ?: ""} · ${(text(pull, "headSha") ?: "").take(7)} · $state", style = MaterialTheme.typography.labelSmall)
                Text("${L("checks")}: ${text(checks, "passing") ?: 0} passing · ${text(checks, "failing") ?: 0} failing · ${text(checks, "pending") ?: 0} pending", style = MaterialTheme.typography.labelSmall)
                OpenInGitHub(text(pull, "url"), stopVoice)
            }
        }
        GitHubModel.list(preview, "warnings").forEach { warning -> Text((warning as? JsonPrimitive)?.contentOrNull ?: "", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        text(preview, "body")?.takeIf { it.isNotEmpty() }?.let { DocOr(preview?.get("bodyDoc"), it, open = rememberRichOpen(stopVoice)) }
        text(preview, "diff")?.takeIf { it.isNotEmpty() }?.let { Details(L("diff"), it, open = true, language = "diff") }
        if (status == "pending") {
            val expires = (row["expiresAt"] as? JsonPrimitive)?.doubleOrNull?.let { DateTimeFormatter.ofLocalizedTime(FormatStyle.MEDIUM).format(Instant.ofEpochSecond(it.toLong()).atZone(ZoneId.systemDefault())) }
            Text(L("pendingNote") + (expires?.let { " Review expires $it." } ?: ""), style = MaterialTheme.typography.bodySmall)
            if (GitHubModel.flag(row, "requiresTypedConfirmation")) OrbitTextField(value = typed, onValueChange = { typed = it }, label = { Text(prompt) }, modifier = Modifier.fillMaxWidth().semantics { contentDescription = prompt }, singleLine = true)
            Row {
                OrbitButton(kind = OrbitButtonKind.Primary, enabled = !store.busy && ready, onClick = { store.approve(row, typed) }, voiceLabel = L("approve")) { Text(L("approve")) }
                Spacer(Modifier.width(8.dp))
                OrbitButton(enabled = !store.busy, onClick = { store.cancel(row) }, voiceLabel = L("reject")) { Text(L("reject")) }
            }
        }
        if (status == "unknown") {
            Text(L("unknownNote"), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            OrbitButton(enabled = !store.busy, onClick = { store.check(row) }, voiceLabel = L("checkGithub")) { Text(L("checkGithub")) }
        }
        OpenInGitHub(text(GitHubModel.obj(row, "result"), "url"), stopVoice)
        val raw = row["arguments"]; val outcome = row["result"]?.takeIf { it !is JsonNull }
        if (raw != null || outcome != null) OrbitDisclosure("Details") {
            raw?.let { Text(L("exactArguments"), style = MaterialTheme.typography.labelMedium); CodeBlock(pretty.encodeToString(JsonElement.serializer(), it), "json") }
            outcome?.let { Text(L("result"), style = MaterialTheme.typography.labelMedium); CodeBlock(pretty.encodeToString(JsonElement.serializer(), it), "json") }
        }
        if (store.error.isNotBlank()) Text(store.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
@Composable
fun GitHubListCard(data: JsonObject, stopVoice: () -> Unit) {
    val items = GitHubModel.list(data, "items")
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (items.isEmpty()) Text("Nothing found.", style = MaterialTheme.typography.bodyMedium)
        items.forEach { item ->
            val number = text(item, "number")?.takeIf { it.isNotEmpty() && it != "0" }?.let { "#$it" }
            val author = text(item, "author")?.takeIf { it.isNotEmpty() }?.let { "@$it" }
            val safe = GitHubModel.safeGitHubURL(text(item, "url")); val context = LocalContext.current
            Column(if (safe == null) Modifier.fillMaxWidth() else Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(role = androidx.compose.ui.semantics.Role.Button, onClickLabel = L("openInGithub")) { stopVoice(); context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(safe)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }) {
                Text(text(item, "title") ?: "", style = MaterialTheme.typography.titleSmall)
                Text(listOfNotNull(text(item, "repo")?.takeIf { it != text(item, "title") }, number, text(item, "state"), author).filter { it.isNotEmpty() }.joinToString(" · "), style = MaterialTheme.typography.labelSmall)
            }
        }
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
@Composable
fun GitHubItemCard(data: JsonObject, stopVoice: () -> Unit) {
    val checks = GitHubModel.obj(data, "checks")
    val labelsList = GitHubModel.list(data, "labels").mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
    val reviews = GitHubModel.list(data, "reviews")
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(listOfNotNull(text(data, "repo"), text(data, "state"), text(data, "author")?.takeIf { it.isNotEmpty() }?.let { "@$it" }, text(data, "visibility")?.takeIf { it.isNotEmpty() }?.let { visibility(it) }).filter { it.isNotEmpty() }.joinToString(" · "), style = MaterialTheme.typography.labelSmall)
        if (text(data, "itemKind") == "pr") Text("${text(data, "head") ?: ""} → ${text(data, "base") ?: ""} · ${text(data, "mergeableState") ?: ""} · ${L("checks")}: ${text(checks, "passing") ?: 0} passing · ${text(checks, "failing") ?: 0} failing · ${text(checks, "pending") ?: 0} pending", style = MaterialTheme.typography.labelSmall)
        if (labelsList.isNotEmpty()) Text(labelsList.joinToString(" · "), style = MaterialTheme.typography.labelSmall)
        text(data, "body")?.takeIf { it.isNotEmpty() }?.let { DocOr(data["bodyDoc"], it, open = rememberRichOpen(stopVoice)) }
        if (reviews.isNotEmpty()) Text("Reviews: " + reviews.joinToString(" · ") { "@${text(it, "author") ?: ""} ${(text(it, "state") ?: "").lowercase()}" }, style = MaterialTheme.typography.labelSmall)
        GitHubModel.list(data, "runs").forEach { run ->
            Column { Text("${text(run, "name") ?: ""} · ${text(run, "conclusion") ?: text(run, "status") ?: ""} · ${text(run, "branch") ?: ""}", style = MaterialTheme.typography.bodySmall); OpenInGitHub(text(run, "url"), stopVoice) }
        }
        GitHubModel.list(data, "comments").forEach { comment ->
            Column {
                Text("@${text(comment, "author") ?: ""}", style = MaterialTheme.typography.labelSmall, fontWeight = androidx.compose.ui.text.font.FontWeight.Bold)
                DocOr((comment as? JsonObject)?.get("doc"), text(comment, "body"), open = rememberRichOpen(stopVoice))
            }
        }
        text(data, "extra")?.takeIf { it.isNotEmpty() }?.let { CodeBlock(it, text(data, "extraLanguage")?.takeIf { language -> language.isNotEmpty() } ?: "diff") }
        OpenInGitHub(text(data, "url"), stopVoice)
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
@Composable
fun GitHubCodeCard(data: JsonObject, stopVoice: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(listOfNotNull(text(data, "repo"), text(data, "path"), text(data, "ref")).filter { it.isNotEmpty() }.joinToString(" · ") + if (GitHubModel.flag(data, "truncated")) " · clipped" else "", style = MaterialTheme.typography.labelSmall)
        val doc = RichText.docOf(data["doc"])
        if (doc != null) RichText(doc, open = rememberRichOpen(stopVoice), moreHint = L("openInGithub"))
        else CodeBlock(text(data, "text") ?: "", text(data, "language"), lines = text(data, "codeKind") == "file")
        OpenInGitHub(text(data, "url"), stopVoice)
        Text(L("untrusted"), style = MaterialTheme.typography.labelSmall)
    }
}
