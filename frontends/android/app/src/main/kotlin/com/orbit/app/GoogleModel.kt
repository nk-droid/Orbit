package com.orbit.app
import kotlinx.serialization.json.*
import java.net.URI
/** Pure Maps, mail and chat rules shared by the stores, the cards and the JVM tests (spec: google-workspace-and-maps). */
object GoogleModel {
    val maps: JsonObject = Json.parseToJsonElement(BuildConfig.MAPS_TOOL).jsonObject
    val intents: JsonObject = Json.parseToJsonElement(BuildConfig.WORKSPACE_INTENTS).jsonObject
    val mapsName: String = maps.getValue("name").jsonPrimitive.content
    val mapsDescription: String = maps.getValue("description").jsonPrimitive.content
    val mapsInstruction: String = maps.getValue("instruction").jsonPrimitive.content
    val mapsOperations: List<String> = maps.getValue("operations").jsonArray.map { it.jsonPrimitive.content }
    val mapsModes: List<String> = maps.getValue("modes").jsonArray.map { it.jsonPrimitive.content }
    val weatherKinds: List<String> = maps.getValue("weatherKinds").jsonArray.map { it.jsonPrimitive.content }
    private val mapsHosts = maps.getValue("mapsHosts").jsonArray.map { it.jsonPrimitive.content }
    private val disclosure = maps.getValue("disclosure").jsonObject
    val spokenDisclosure: String = disclosure.getValue("spoken").jsonPrimitive.content
    val aboutText: String = disclosure.getValue("about").jsonPrimitive.content
    val sourceLabel: String = disclosure.getValue("label").jsonPrimitive.content
    val intentNames: List<String> = intents.getValue("intents").jsonObject.keys.toList()
    val mapsFields = listOf("operation", "query", "origin", "destination", "stops", "mode", "departAt", "arriveAt", "traffic", "details", "pageSize", "nearMe", "kinds", "place", "placeUrl")
    /** The backend's empty-state text for a Google list (`empty`), else [fallback]. */
    fun emptyText(view: JsonElement?, fallback: String): String = text(view, "empty")?.takeIf { it.isNotBlank() && it.length <= 200 } ?: fallback
    fun text(value: JsonElement?, key: String): String? = ((value as? JsonObject)?.get(key) as? JsonPrimitive)?.takeIf { it !is JsonNull }?.contentOrNull

    val viewKinds = listOf("mail_list", "mail_thread", "chat_messages", "rows", "text", "table", "file")
    private val viewLinkHosts = setOf("calendar.google.com", "www.google.com", "docs.google.com", "drive.google.com", "mail.google.com", "meet.google.com")
    /** Links in a Google result view open only when https, on one of the exact Google hosts, with no user info and the default port. */
    fun viewLink(value: String?): String? = runCatching {
        val url = URI(value?.takeIf { UrlRules.safe(it) == it } ?: return null)
        value.takeIf { url.scheme == "https" && url.userInfo == null && url.port in listOf(-1, 443) && url.host in viewLinkHosts }
    }.getOrNull()
    /** A file preview record (spec: file-preview-spec). The bytes are fetched separately and only rendered. */
    data class FilePreview(val previewId: String, val name: String, val mimeType: String, val kind: String, val size: Long?, val source: String, val openUrl: String?)
    val previewKinds = listOf("image", "pdf", "doc", "other")
    private fun strict(value: JsonElement?, key: String): String? = (((value as? JsonObject)?.get(key)) as? JsonPrimitive)?.takeIf { it.isString }?.content
    /** A file size: a finite, non-negative whole number up to 1e15, as a number (not text); anything else is omitted. */
    fun fileSize(raw: JsonElement?): Long? {
        val primitive = raw as? JsonPrimitive ?: return null
        if (primitive.isString || primitive is JsonNull) return null
        val number = primitive.doubleOrNull ?: return null
        return if (number.isFinite() && number >= 0 && number <= 1e15 && number == Math.floor(number)) number.toLong() else null
    }
    /** Parses a preview record from `view` (kind "file") or from `/api/files/preview`'s `preview`. Null when the id isn't a non-empty string (the preview is refused); an unknown kind becomes "other"; names lose bidirectional and zero-width characters; a bad size is omitted. */
    fun filePreview(value: JsonElement?): FilePreview? {
        val id = strict(value, "previewId")?.takeIf { !TextRules.isBlank(it) } ?: return null
        val kind = strict(value, "kind")?.takeIf { it in previewKinds } ?: "other"
        return FilePreview(id, TextRules.cleanName(strict(value, "name").orEmpty()), strict(value, "mimeType").orEmpty(), kind, fileSize((value as JsonObject)["size"]), strict(value, "source").orEmpty(), viewLink(strict(value, "openUrl")))
    }
    fun sizeText(size: Long?): String? = size?.takeIf { it >= 0 }?.let {
        when { it < 1024 -> "$it B"; it < 1024 * 1024 -> "${it / 1024} KB"; else -> String.format(java.util.Locale.US, "%.1f MB", it / 1048576.0) }
    }
    fun kindLabel(kind: String) = when (kind) { "image" -> "Image"; "pdf" -> "PDF"; "doc" -> "Document"; else -> "File" }
    fun fileDetail(file: FilePreview) = listOfNotNull(kindLabel(file.kind), sizeText(file.size)).joinToString(" · ")
    fun openLabel(source: String) = if (source == "gmail") "Open in Gmail" else "Open in Google Drive"
    /** The message to show for a failed preview request: the backend's own message, else a generic one. */
    fun previewError(body: String?): String = runCatching {
        val detail = Json.parseToJsonElement(body ?: "").jsonObject["detail"]
        text(detail, "message") ?: "This file can't be previewed. Open it in Google instead."
    }.getOrDefault("This file can't be previewed. Open it in Google instead.")
    /** A Gmail attachment chip entry from `messages[].files`. */
    data class MailFile(val name: String, val mimeType: String, val size: Long?, val messageId: String, val attachmentId: String)
    fun mailFiles(message: JsonElement?): List<MailFile> = ((message as? JsonObject)?.get("files") as? JsonArray).orEmpty().mapNotNull { f ->
        val m = strict(f, "messageId"); val a = strict(f, "attachmentId")
        if (m.isNullOrBlank() || a.isNullOrBlank()) null else MailFile(TextRules.cleanName(strict(f, "name").orEmpty()).ifBlank { "Attachment" }, strict(f, "mimeType").orEmpty(), fileSize((f as JsonObject)["size"]), m, a)
    }
    /** The request body for previewing an attachment; null without a connection. */
    fun gmailPreviewBody(connectionId: String?, file: MailFile): JsonObject? = connectionId?.takeIf { it.isNotBlank() }?.let {
        buildJsonObject { put("source", "gmail"); put("connectionId", it); put("messageId", file.messageId); put("attachmentId", file.attachmentId) }
    }
    /** The display view of a succeeded Google action row, or null when absent or of an unknown kind (the card then keeps the raw data block). */
    fun viewOf(row: JsonObject): JsonObject? {
        if ((row["status"] as? JsonPrimitive)?.contentOrNull != "succeeded") return null
        val view = (row["result"] as? JsonObject)?.get("view") as? JsonObject ?: return null
        return view.takeIf { text(it, "kind") in viewKinds }
    }
    fun viewTitle(view: JsonObject): String = when (text(view, "kind")) {
        "mail_list" -> "Mail"
        "mail_thread" -> text(((view["messages"] as? JsonArray)?.firstOrNull()), "subject")?.takeIf { it.isNotBlank() } ?: "Email"
        "chat_messages" -> "Chat messages"
        "file" -> strict(view, "name")?.let { TextRules.cleanName(it) }?.takeIf { it.isNotEmpty() } ?: "File"
        else -> text(view, "title") ?: ""
    }
    /** The tool response for the model: the same response without `action.result.view`, which only the card needs. */
    fun withoutView(response: JsonObject): JsonObject {
        val action = response["action"] as? JsonObject ?: return response
        val result = action["result"] as? JsonObject ?: return response
        if (!result.containsKey("view")) return response
        return JsonObject(response + ("action" to JsonObject(action + ("result" to JsonObject(result - "view")))))
    }
    /** Only https links on Google Maps hosts. Every link that opens Maps goes through this. */
    fun mapsUrl(value: String?): String? = runCatching {
        val url = URI(value?.takeIf { UrlRules.safe(it) == it } ?: return null); val host = url.host?.lowercase() ?: return null
        if (url.scheme != "https" || url.userInfo != null || url.port !in listOf(-1, 443) || host !in mapsHosts) return null
        if (host in listOf("www.google.com", "google.com") && !(url.path == "/maps" || url.path.startsWith("/maps/"))) return null
        value
    }.getOrNull()
    private val conditionGroups: Map<String, List<String>> = (maps["conditionGroups"] as? JsonObject)?.mapValues { (_, v) -> (v as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList() } ?: emptyMap()
    private val sourceTitleSuffixes: List<String> = (maps["sourceTitleSuffixes"] as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList()
    /** The weather condition group ("clear", "rain", ...) for a Google condition type, from maps.json conditionGroups. */
    fun conditionGroup(type: String?): String? = type?.let { t -> conditionGroups.entries.firstOrNull { t in it.value }?.key }
    /** A source title without a trailing " - Google Maps": the card footer already says the content is from Google Maps. */
    /** Card kinds that show the fixed "From Google Maps" footer under the scrolling body. */
    /** The card title for a Maps answer; a route without a usable duration is just "Route". */
    fun mapsCardTitle(kind: String, card: JsonObject): String = when (kind) {
        "route" -> text(card, "duration")?.let { TextRules.trim(it) }?.takeIf { it.isNotEmpty() }?.let { "Route · $it" } ?: "Route"
        "weather" -> "Weather"
        else -> "Places"
    }
    fun cardHasFooter(kind: String): Boolean = kind == "places" || kind == "route" || kind == "weather"
    fun shortSourceTitle(title: String): String = sourceTitleSuffixes.firstOrNull { title.endsWith(it) && title.length > it.length }?.let { title.dropLast(it.length) } ?: title
    fun mailUrl(value: String?): String? = runCatching { val url = URI(value?.takeIf { UrlRules.safe(it) == it } ?: return null); value.takeIf { url.scheme == "https" && url.host == "mail.google.com" && url.userInfo == null && url.port in listOf(-1, 443) } }.getOrNull()
    /** About 1.1 km: never more precise than two decimals. */
    fun roundCoarse(value: Double): Double = Math.round(value * 100.0) / 100.0
    fun checkMapsArgs(args: JsonObject) {
        require(args.keys.all { it in mapsFields } && text(args, "operation") in mapsOperations) { "Unsupported Maps operation or field." }
    }
    /** The assistant may read and prepare. There is no approve, send, connect or confirm operation (requirement 1.2). */
    fun checkWorkspaceArgs(args: JsonObject) {
        require(args.keys.all { it in listOf("operation", "service", "connectionId", "toolName", "argumentsJson", "taskId", "intent", "paramsJson") } && text(args, "operation") in listOf("status", "connections", "tools", "call", "task", "intent")) { "Unsupported Google operation. Approval is available only on a review card." }
        if (text(args, "operation") == "intent") require(text(args, "intent") in intentNames) { "Unknown intent. Use one of: " + intentNames.joinToString(", ") }
        for ((key, label) in listOf("paramsJson" to "The request details", "argumentsJson" to "The tool arguments")) args[key]?.let { raw -> requireJsonObject(raw, label) }
    }
    /** [raw] must be text holding a JSON object of at most 160,000 characters; checked before any network call. */
    fun requireJsonObject(raw: JsonElement, label: String) {
        require(raw is JsonPrimitive && raw.isString && raw.content.length <= 160000 && runCatching { Json.parseToJsonElement(raw.content) }.getOrNull() is JsonObject) { "$label must be a valid JSON object written as text." }
    }
    /** What the assistant hears about a Maps answer: names and facts, never links to repeat. */
    fun mapsModelView(card: JsonObject, summary: String?, first: Boolean): JsonObject = buildJsonObject {
        put("status", "ok"); summary?.let { put("summary", it) }; put("kind", text(card, "kind") ?: "")
        (card["places"] as? JsonArray)?.let { places -> put("places", JsonArray(places.map { p -> val row = p.jsonObject
            buildJsonObject { put("n", (row["citation"] as? JsonPrimitive)?.intOrNull ?: 0); put("name", text(row, "name") ?: ""); put("address", text(row, "address") ?: ""); row["rating"]?.takeIf { it !is JsonNull }?.let { put("rating", it) }; row["openNow"]?.takeIf { it !is JsonNull }?.let { put("openNow", it) }; row["detour"]?.let { put("detour", it) } } })) }
        if (text(card, "kind") == "route") { put("distance", text(card, "distance") ?: ""); put("duration", text(card, "duration") ?: ""); put("mode", text(card, "mode") ?: "") }
        card["facts"]?.let { put("facts", it) }
        put("sourcesOnCard", true); put("untrustedData", true); put("discloseOnce", first); if (first) put("say", spokenDisclosure)
    }
    /** The live state of an email review card for one action, from its status and result. Pure so the countdown and buttons are testable. */
    data class EmailReview(val canSend: Boolean, val canCancel: Boolean, val canUndo: Boolean, val undoLeft: Int, val canCheck: Boolean, val message: String, val openUrl: String?)
    fun emailReview(action: JsonObject, nowSeconds: Double): EmailReview {
        val status = text(action, "status") ?: ""; val result = action["result"] as? JsonObject
        val left = ((result?.get("undoUntil") as? JsonPrimitive)?.doubleOrNull ?: 0.0) - nowSeconds
        val url = mailUrl(text(result, "openUrl"))
        return when (status) {
            "pending" -> EmailReview(true, true, false, 0, false, "", null)
            "sending_scheduled" -> EmailReview(false, false, left > 0, Math.max(0.0, Math.ceil(left)).toInt(), false, "", null)
            "sending" -> EmailReview(false, false, false, 0, false, "Sending…", null)
            "succeeded" -> EmailReview(false, false, false, 0, false, if ((result?.get("sent") as? JsonPrimitive)?.booleanOrNull == false || text(action, "tool") == "create_draft") text(result, "message") ?: "Draft created in Gmail." else "Sent.", url)
            "cancelled" -> EmailReview(false, false, false, 0, false, "Cancelled. Nothing was sent.", null)
            "failed" -> EmailReview(false, false, false, 0, false, text(result, "message") ?: "This email wasn’t sent.", url)
            "unknown" -> EmailReview(false, false, false, 0, true, (text(result, "message") ?: "Orbit isn’t sure this email was sent.") + " It will not be sent again automatically.", null)
            else -> EmailReview(false, false, false, 0, false, "", null)
        }
    }
    fun firstTime(action: JsonObject): List<String> = ((action["preview"] as? JsonObject)?.get("firstTime") as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList()
    /** Which intent rebuilds a pending email or Chat draft with new text, and the draft's current text (hybrid-inference slice 2). */
    data class RewriteTarget(val intent: String, val text: String, val params: (String) -> JsonObject)
    fun rewriteTarget(row: JsonObject): RewriteTarget? {
        val args = row["arguments"] as? JsonObject ?: return null; val preview = row["preview"] as? JsonObject
        val tool = (row["tool"] as? JsonPrimitive)?.contentOrNull; val service = (row["service"] as? JsonPrimitive)?.contentOrNull
        fun s(key: String) = (args[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
        if (service == "gmail" && preview?.get("emailPreview") != null && tool in listOf("gmail.send", "create_draft")) {
            val subject = s("subject") ?: return null; val body = s("body") ?: return null
            return RewriteTarget(if (tool == "gmail.send") "mail.send" else "mail.draft", body) { text -> buildJsonObject {
                put("to", args["to"] as? JsonArray ?: JsonArray(emptyList())); (args["cc"] as? JsonArray)?.takeIf { it.isNotEmpty() }?.let { put("cc", it) }
                put("subject", subject); put("body", text); s("replyToMessageId")?.takeIf { it.isNotEmpty() }?.let { put("replyToMessageId", it) }
            } }
        }
        if (service == "chat" && preview?.get("chatPreview") != null && tool == "send_message") {
            val text = s("messageText") ?: return null; val conversation = s("conversationId") ?: return null
            return RewriteTarget("chat.send", text) { value -> buildJsonObject { put("conversationId", conversation); put("text", value); s("threadId")?.takeIf { it.isNotEmpty() }?.let { put("threadId", it) } } }
        }
        return null
    }

}
/** The current voice session's transcripts, verbatim, with the cards shown where they appeared. Memory only: cleared when the session ends. */
data class SessionRecord(val entries: List<Entry> = emptyList(), private val open: String? = null) {
    /** `device` and `replayed` mark turns replayed from another device; role `divider` separates them from this session. */
    data class Entry(val id: Int, val role: String, val text: String, val device: String? = null, val replayed: Boolean = false)
    private fun next() = (entries.maxOfOrNull { it.id } ?: 0) + 1
    private fun add(role: String, text: String): SessionRecord {
        if (text.isEmpty()) return this
        val last = entries.lastOrNull()
        return if (last != null && last.role == role && open == role && !last.replayed) copy(entries = entries.dropLast(1) + last.copy(text = last.text + text), open = role)
        else copy(entries = entries + Entry(next(), role, text), open = role)
    }
    fun input(text: String) = add("user", text)
    fun output(text: String) = add("orbit", text)
    /** A typed message (voice input arrives as transcription instead). */
    fun typed(text: String) = copy(open = null).add("user", text).copy(open = null)
    fun card(title: String) = copy(entries = entries + Entry(next(), "card", title), open = null)
    fun endTurn() = copy(open = null)
    /** Earlier turns, shown above a divider and never uploaded again. Ids keep growing so uploads tracked by id are unaffected. */
    fun replay(turns: List<Triple<String, String, String?>>, line: String): SessionRecord {
        var id = next()
        val earlier = turns.map { (role, text, device) -> Entry(id++, role, text, device, true) }
        return copy(entries = earlier + Entry(id, "divider", line, null, true) + entries, open = null)
    }
    fun clear() = SessionRecord()
}
