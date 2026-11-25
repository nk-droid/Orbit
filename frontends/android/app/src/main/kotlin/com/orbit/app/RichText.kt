package com.orbit.app
import kotlinx.serialization.json.*
import java.util.regex.Pattern

/**
 * Rich text in cards (spec: .kiro/specs/rich-text), the Android side. Remote content arrives as a finished tree (`doc`)
 * from the backend; model-written text (notes, replies) is parsed here with the light markdown subset. Renderers only
 * ever see the tree. The rules are a line-by-line port of frontends/web/src/lib/rich-text.ts; shared/fixtures/rich-text-light.json
 * pins them. This file is pure Kotlin (no Compose) so JVM tests can check it.
 */
sealed interface RtInline
data class RtText(val t: String, val marks: List<String> = emptyList()) : RtInline
data class RtLink(val url: String, val inlines: List<RtInline>) : RtInline
data class RtMention(val kind: String, val label: String, val url: String? = null) : RtInline
object RtBreak : RtInline
data class RtItem(val checked: Boolean?, val blocks: List<RtBlock>)
sealed interface RtBlock
data class RtHeading(val level: Int, val inlines: List<RtInline>) : RtBlock
data class RtParagraph(val inlines: List<RtInline>) : RtBlock
data class RtList(val ordered: Boolean, val start: Int?, val items: List<RtItem>) : RtBlock
data class RtQuote(val blocks: List<RtBlock>) : RtBlock
data class RtCallout(val tone: String, val blocks: List<RtBlock>) : RtBlock
data class RtDetails(val summary: List<RtInline>, val blocks: List<RtBlock>) : RtBlock
data class RtCode(val language: String?, val text: String, val lines: Boolean? = null) : RtBlock
data class RtTable(val header: List<List<RtInline>>, val rows: List<List<List<RtInline>>>, val align: List<String?>?) : RtBlock
object RtRule : RtBlock
data class RtColumns(val columns: List<List<RtBlock>>) : RtBlock
data class RtRef(val kind: String, val title: String, val url: String?) : RtBlock
data class RtDoc(val blocks: List<RtBlock>, val truncatedBlocks: Int? = null, val truncatedChars: Int? = null)

object RichText {
    val config: JsonObject = Json.parseToJsonElement(BuildConfig.RICH_TEXT).jsonObject
    private val labels = config.getValue("labels").jsonObject
    fun label(key: String): String = (labels[key] as? JsonPrimitive)?.contentOrNull ?: key
    fun refKind(kind: String): String = ((labels["refKinds"] as? JsonObject)?.get(kind) as? JsonPrimitive)?.contentOrNull ?: kind
    private val schemes: Set<String> = config.getValue("linkSchemes").jsonArray.map { it.jsonPrimitive.content }.toSet()
    val maxDepth: Int = (config.getValue("limits").jsonObject["depth"] as? JsonPrimitive)?.intOrNull ?: 8
    private val codeLanguages = config.getValue("codeLanguages").jsonObject

    /** The colouring a code block gets for a language name: diff, json, log or plain code (web `CodeBlock`). */
    fun codeKind(language: String?): String {
        if (language == null) return "code"
        fun has(kind: String) = (codeLanguages[kind] as? JsonArray)?.any { it.jsonPrimitive.content == language } == true
        return when { has("diff") -> "diff"; language == "json" -> "json"; language == "log" -> "log"; else -> "code" }
    }

    // ------------------------------------------------------------------ JavaScript-compatible character rules
    /** JavaScript's `\s` and `String.trim` whitespace set (Kotlin's isWhitespace differs on U+FEFF and a few others). */
    internal fun isJsSpace(c: Char) = c == ' ' || c in '\t'..'\r' || c == '\u00a0' || c == '\u1680' || c in '\u2000'..'\u200a' || c == '\u2028' || c == '\u2029' || c == '\u202f' || c == '\u205f' || c == '\u3000' || c == '\ufeff'
    internal fun jsTrim(value: String) = value.trim { isJsSpace(it) }
    internal const val JS_S = "\\t-\\r \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff"
    private const val DOT = "[^\\n\\r\\u2028\\u2029]"
    private val HIDDEN = Regex("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
    private val UNSAFE_CHAR = Regex("[$JS_S\u0000-\u001f\u007f]")

    // ------------------------------------------------------------------ URLs
    /** http or https through [UrlRules.safe], or mailto with an address; anything else is null and renders as text. */
    fun safeUrl(raw: String?): String? {
        if (raw == null) return null
        val value = jsTrim(raw)
        if (value.isEmpty() || value.length > UrlRules.MAX_LENGTH || UNSAFE_CHAR.containsMatchIn(value) || HIDDEN.containsMatchIn(value)) return null
        if (value.length > 7 && value.substring(0, 7).equals("mailto:", ignoreCase = true)) return if (value.contains('@')) value else null
        return UrlRules.safe(value)
    }
    /** The host part of an authority (port removed), or null when it is malformed. */
    private fun hostOf(authority: String): String? {
        val host: String; val port: String?
        if (authority.startsWith("[")) {
            val end = authority.indexOf(']'); if (end < 0) return null
            host = authority.substring(0, end + 1); port = authority.substring(end + 1).removePrefix(":").takeIf { authority.length > end + 1 }
            if (authority.length > end + 1 && !authority.substring(end + 1).startsWith(":")) return null
            if (!Regex("\\[[0-9A-Fa-f:.]+]").matches(host)) return null
        } else {
            val split = authority.lastIndexOf(':')
            host = if (split >= 0) authority.substring(0, split) else authority; port = if (split >= 0) authority.substring(split + 1) else null
            if (host.any { it.code < 0x80 && !(it.isLetterOrDigit() || it in "._~%-") }) return null
        }
        if (port != null && !Regex("\\d{0,5}").matches(port)) return null
        return host
    }
    private val DOMAIN = Pattern.compile("^(?:https?://)?([a-z0-9-]+(?:\\.[a-z0-9-]+)+)/?\\z", Pattern.CASE_INSENSITIVE)
    /** The domain a link's visible text claims, or null when the text isn't a bare domain (web `DOMAIN`). */
    fun claimedDomain(label: String): String? = DOMAIN.matcher(jsTrim(label)).takeIf { it.find() }?.group(1)?.lowercase()
    /** The host a link really opens, decoded from punycode for display. */
    fun linkHost(url: String): String {
        val colon = url.indexOf(':'); if (colon <= 0) return ""
        if (url.substring(0, colon).lowercase() == "mailto") return url.substring(colon + 1).takeWhile { it != '?' && it != '#' }
        val rest = url.substring(colon + 1); if (!rest.startsWith("//")) return ""
        val authority = rest.substring(2).takeWhile { it != '/' && it != '?' && it != '#' && it != '\\' }.substringAfterLast('@')
        val host = (hostOf(authority) ?: return "").lowercase()
        return decodeHost(host)
    }
    private fun decodeHost(host: String) = host.split('.').joinToString(".") { label -> if (label.startsWith("xn--")) punycodeDecode(label.substring(4)) ?: label else label }
    internal fun punycodeDecode(input: String): String? {
        val base = 36; val tMin = 1; val tMax = 26; val skew = 38; val damp = 700
        var n = 128L; var i = 0L; var bias = 72L
        val basic = input.lastIndexOf('-'); val output = ArrayList<Int>()
        for (j in 0 until maxOf(basic, 0)) output.add(input[j].code)
        var index = if (basic > 0) basic + 1 else 0
        while (index < input.length) {
            val oldi = i
            var w = 1L; var k = base
            while (true) {
                if (index >= input.length) return null
                val code = input[index++].code
                val digit = if (code - 48 < 10) code - 22 else if (code - 65 < 26) code - 65 else if (code - 97 < 26) code - 97 else base
                if (digit < 0 || digit >= base) return null
                i += digit * w
                val t = if (k <= bias) tMin else if (k >= bias + tMax) tMax else (k - bias).toInt()
                if (digit < t) break
                w *= base - t
                if (w > 0x7fffffffL * 64 || i > 0x7fffffffL * 64) return null
                k += base
            }
            val length = output.size + 1
            var delta = if (oldi == 0L) (i - oldi) / damp else (i - oldi) shr 1
            delta += delta / length
            var kk = 0
            while (delta > ((base - tMin) * tMax) / 2) { delta /= (base - tMin); kk += base }
            bias = kk + ((base - tMin + 1) * delta) / (delta + skew)
            n += i / length; i %= length
            if (n > 0x10FFFF) return null
            output.add(i.toInt(), n.toInt()); i++
        }
        return runCatching { buildString { output.forEach { appendCodePoint(it) } } }.getOrNull()
    }

    // ------------------------------------------------------------------ JSON <-> tree
    /** The model's copy of a tool result never carries render trees (spec §5.2). */
    fun withoutDocs(value: JsonElement): JsonElement = when (value) {
        is JsonArray -> JsonArray(value.map { withoutDocs(it) })
        is JsonObject -> JsonObject(value.filterKeys { it != "doc" && it != "bodyDoc" }.mapValues { withoutDocs(it.value) })
        else -> value
    }
    fun withoutDocs(value: JsonObject): JsonObject = withoutDocs(value as JsonElement) as JsonObject

    private val MARKS = listOf("bold", "code", "italic", "strike", "underline")
    private const val MAX_DEPTH = 16
    /** Reads a render tree. Unknown block or inline types are dropped; anything that isn't a tree returns null. */
    fun docOf(value: JsonElement?): RtDoc? {
        val obj = value as? JsonObject ?: return null
        val blocks = obj["blocks"] as? JsonArray ?: return null
        val cut = obj["truncated"] as? JsonObject
        return RtDoc(readBlocks(blocks, 0), (cut?.get("blocks") as? JsonPrimitive)?.intOrNull, (cut?.get("chars") as? JsonPrimitive)?.intOrNull)
    }
    private fun str(o: JsonObject, key: String) = (o[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
    private fun readBlocks(array: JsonArray?, depth: Int): List<RtBlock> = if (array == null || depth > MAX_DEPTH) emptyList() else array.mapNotNull { (it as? JsonObject)?.let { block -> readBlock(block, depth) } }
    private fun readInlines(array: JsonElement?): List<RtInline> = (array as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let { inline -> readInline(inline) } } ?: emptyList()
    private fun readInline(o: JsonObject): RtInline? = when (str(o, "type")) {
        "text" -> RtText(str(o, "t") ?: "", (o["marks"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull?.takeIf { mark -> mark in MARKS } } ?: emptyList())
        "link" -> RtLink(str(o, "url") ?: "", readInlines(o["inlines"]))
        "mention" -> RtMention(str(o, "kind") ?: "user", str(o, "label") ?: "", str(o, "url"))
        "break" -> RtBreak
        else -> null
    }
    private fun readBlock(o: JsonObject, depth: Int): RtBlock? = when (str(o, "type")) {
        "heading" -> RtHeading(((o["level"] as? JsonPrimitive)?.intOrNull ?: 1).coerceIn(1, 3), readInlines(o["inlines"]))
        "paragraph" -> RtParagraph(readInlines(o["inlines"]))
        "list" -> RtList((o["ordered"] as? JsonPrimitive)?.booleanOrNull == true, (o["start"] as? JsonPrimitive)?.intOrNull,
            (o["items"] as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let { item -> RtItem((item["checked"] as? JsonPrimitive)?.booleanOrNull, readBlocks(item["blocks"] as? JsonArray, depth + 1)) } } ?: emptyList())
        "quote" -> RtQuote(readBlocks(o["blocks"] as? JsonArray, depth + 1))
        "callout" -> RtCallout(str(o, "tone")?.takeIf { it in listOf("info", "warn", "alert", "ok") } ?: "info", readBlocks(o["blocks"] as? JsonArray, depth + 1))
        "details" -> RtDetails(readInlines(o["summary"]), readBlocks(o["blocks"] as? JsonArray, depth + 1))
        "code" -> RtCode(str(o, "language"), str(o, "text") ?: "", (o["lines"] as? JsonPrimitive)?.booleanOrNull)
        "table" -> RtTable((o["header"] as? JsonArray)?.map { readInlines(it) } ?: emptyList(), (o["rows"] as? JsonArray)?.map { row -> (row as? JsonArray)?.map { readInlines(it) } ?: emptyList() } ?: emptyList(),
            (o["align"] as? JsonArray)?.map { (it as? JsonPrimitive)?.takeIf { p -> p !is JsonNull }?.contentOrNull })
        "rule" -> RtRule
        "columns" -> RtColumns((o["columns"] as? JsonArray)?.map { readBlocks(it as? JsonArray, depth + 1) } ?: emptyList())
        "ref" -> RtRef(str(o, "kind")?.takeIf { it in listOf("page", "database", "file", "image", "embed") } ?: "page", str(o, "title") ?: "", str(o, "url"))
        else -> null
    }
    fun toJson(inline: RtInline): JsonObject = when (inline) {
        is RtText -> buildJsonObject { put("type", "text"); put("t", inline.t); if (inline.marks.isNotEmpty()) put("marks", JsonArray(inline.marks.map { JsonPrimitive(it) })) }
        is RtLink -> buildJsonObject { put("type", "link"); put("url", inline.url); put("inlines", JsonArray(inline.inlines.map { toJson(it) })) }
        is RtMention -> buildJsonObject { put("type", "mention"); put("kind", inline.kind); put("label", inline.label); inline.url?.let { put("url", it) } }
        RtBreak -> buildJsonObject { put("type", "break") }
    }
    private fun inlinesJson(items: List<RtInline>) = JsonArray(items.map { toJson(it) })
    private fun blocksJson(items: List<RtBlock>) = JsonArray(items.map { toJson(it) })
    fun toJson(block: RtBlock): JsonObject = when (block) {
        is RtHeading -> buildJsonObject { put("type", "heading"); put("level", block.level); put("inlines", inlinesJson(block.inlines)) }
        is RtParagraph -> buildJsonObject { put("type", "paragraph"); put("inlines", inlinesJson(block.inlines)) }
        is RtList -> buildJsonObject { put("type", "list"); put("ordered", block.ordered); block.start?.let { put("start", it) }
            put("items", JsonArray(block.items.map { item -> buildJsonObject { item.checked?.let { put("checked", it) }; put("blocks", blocksJson(item.blocks)) } })) }
        is RtQuote -> buildJsonObject { put("type", "quote"); put("blocks", blocksJson(block.blocks)) }
        is RtCallout -> buildJsonObject { put("type", "callout"); put("tone", block.tone); put("blocks", blocksJson(block.blocks)) }
        is RtDetails -> buildJsonObject { put("type", "details"); put("summary", inlinesJson(block.summary)); put("blocks", blocksJson(block.blocks)) }
        is RtCode -> buildJsonObject { put("type", "code"); block.language?.let { put("language", it) }; put("text", block.text); block.lines?.let { put("lines", it) } }
        is RtTable -> buildJsonObject { put("type", "table"); put("header", JsonArray(block.header.map { inlinesJson(it) })); put("rows", JsonArray(block.rows.map { row -> JsonArray(row.map { inlinesJson(it) }) }))
            block.align?.let { align -> put("align", JsonArray(align.map { if (it == null) JsonNull else JsonPrimitive(it) })) } }
        RtRule -> buildJsonObject { put("type", "rule") }
        is RtColumns -> buildJsonObject { put("type", "columns"); put("columns", JsonArray(block.columns.map { blocksJson(it) })) }
        is RtRef -> buildJsonObject { put("type", "ref"); put("kind", block.kind); put("title", block.title); block.url?.let { put("url", it) } }
    }
    fun toJson(doc: RtDoc): JsonObject = buildJsonObject {
        put("v", 1); put("blocks", blocksJson(doc.blocks))
        if (doc.truncatedBlocks != null || doc.truncatedChars != null) put("truncated", buildJsonObject { doc.truncatedBlocks?.let { put("blocks", it) }; doc.truncatedChars?.let { put("chars", it) } })
    }

    // ------------------------------------------------------------------ light markdown (model-written text)
    private const val ESCAPABLE = "\\`*_~[]()#>-+.!|{}"
    private fun sortMarks(marks: List<String>) = MARKS.filter { it in marks }
    private fun isSpace(char: Char?) = char == null || isJsSpace(char)
    private fun isWord(char: Char?): Boolean {
        if (char == null) return false
        return when (Character.getType(char).toByte()) {
            Character.UPPERCASE_LETTER, Character.LOWERCASE_LETTER, Character.TITLECASE_LETTER, Character.MODIFIER_LETTER, Character.OTHER_LETTER,
            Character.DECIMAL_DIGIT_NUMBER, Character.LETTER_NUMBER, Character.OTHER_NUMBER -> true
            else -> false
        }
    }
    private val DELIMITERS = listOf("***" to listOf("bold", "italic"), "**" to listOf("bold"), "__" to listOf("bold"), "~~" to listOf("strike"), "*" to listOf("italic"), "_" to listOf("italic"))
    private const val TRAILING = ".,;:!?'\")]}"
    private val LINK = Pattern.compile("\\[([^\\[\\]\\n]+)]\\(([^()$JS_S]+)\\)")
    private val BARE_URL = Pattern.compile("https?://[^$JS_S<>()\\[\\]]+")
    private fun pushInline(out: MutableList<RtInline>, node: RtInline) {
        val last = out.lastOrNull()
        if (node is RtText) {
            if (node.t.isEmpty()) return
            if (last is RtText && last.marks == node.marks) { out[out.size - 1] = RtText(last.t + node.t, last.marks); return }
        }
        out.add(node)
    }
    private fun textNode(t: String, marks: List<String>): RtInline = RtText(t, sortMarks(marks))
    /** Inline rules, scanned left to right; the first rule that matches at a position wins. */
    fun parseInline(source: String, marks: List<String> = emptyList(), links: Boolean = true): List<RtInline> {
        val out = ArrayList<RtInline>()
        val buffer = StringBuilder(); var i = 0
        // Whether a position can close a delimiter does not depend on the opener, so each list is built once (linear) and searched.
        val closerCache = HashMap<String, IntArray>()
        var nextNewline = -1
        fun closersFor(delimiter: String): IntArray = closerCache.getOrPut(delimiter) {
            val found = ArrayList<Int>()
            for (k in 1..source.length - delimiter.length) {
                if (!source.startsWith(delimiter, k) || isSpace(source.getOrNull(k - 1))) continue
                if (delimiter == "*" && (source.getOrNull(k + 1) == '*' || source.getOrNull(k - 1) == '*')) continue
                if (delimiter == "_" && (source.getOrNull(k + 1) == '_' || source.getOrNull(k - 1) == '_')) continue
                if (delimiter[0] == '_' && isWord(source.getOrNull(k + delimiter.length))) continue
                found.add(k)
            }
            found.toIntArray()
        }
        fun flush() { if (buffer.isNotEmpty()) { pushInline(out, textNode(buffer.toString(), marks)); buffer.setLength(0) } }
        scan@ while (i < source.length) {
            val char = source[i]
            if (char == '\\' && i + 1 < source.length && ESCAPABLE.indexOf(source[i + 1]) >= 0) { buffer.append(source[i + 1]); i += 2; continue }
            if (char == '\n') { flush(); out.add(RtBreak); i++; continue }
            if (char == '`') {
                val close = source.indexOf('`', i + 1)
                if (close > i + 1 && !source.substring(i + 1, close).contains('\n')) { flush(); pushInline(out, textNode(source.substring(i + 1, close), marks + "code")); i = close + 1; continue }
            }
            if (links && char == '[') {
                val match = LINK.matcher(source).region(i, source.length)
                if (match.lookingAt()) {
                    flush()
                    val url = safeUrl(match.group(2)); val inner = parseInline(match.group(1), marks, false)
                    if (url != null) out.add(RtLink(url, inner.map { node -> if (node is RtText) RtText(node.t.replace(HIDDEN, ""), node.marks) else node }))
                    else inner.forEach { pushInline(out, it) }
                    i += match.end() - match.start(); continue
                }
            }
            if (links && (source.startsWith("https://", i) || source.startsWith("http://", i)) && !isWord(source.getOrNull(i - 1))) {
                val match = BARE_URL.matcher(source).region(i, source.length)
                if (match.lookingAt()) {
                    var url = match.group()
                    while (url.isNotEmpty() && TRAILING.indexOf(url.last()) >= 0) url = url.dropLast(1)
                    val safe = safeUrl(url)
                    if (safe != null) { flush(); out.add(RtLink(safe, listOf(textNode(url, marks)))); i += url.length; continue }
                }
            }
            for ((delimiter, added) in DELIMITERS) {
                if (!source.startsWith(delimiter, i)) continue
                val underscore = delimiter[0] == '_'; val after = source.getOrNull(i + delimiter.length)
                if (isSpace(after) || (underscore && isWord(source.getOrNull(i - 1)))) break
                // First valid closer at or after `from`; a newline between the opener and it means no closer.
                val closers = closersFor(delimiter)
                val from = i + delimiter.length + 1
                var lo = 0; var hi = closers.size
                while (lo < hi) { val mid = (lo + hi) ushr 1; if (closers[mid] < from) lo = mid + 1 else hi = mid }
                var close = if (lo < closers.size) closers[lo] else -1
                if (close >= 0) {
                    if (nextNewline < i + delimiter.length) nextNewline = source.indexOf('\n', i + delimiter.length).let { if (it < 0) Int.MAX_VALUE else it }
                    if (nextNewline < close) close = -1
                }
                if (close < 0) break
                flush()
                parseInline(source.substring(i + delimiter.length, close), marks + added, links).forEach { pushInline(out, it) }
                i = close + delimiter.length
                continue@scan
            }
            buffer.append(char); i++
        }
        flush()
        return out
    }
    private fun blankText(node: RtInline?) = node is RtText && jsTrim(node.t).isEmpty()
    private fun trimInlines(items: List<RtInline>): List<RtInline> {
        val out = ArrayList(items)
        while (out.isNotEmpty() && (out.last() === RtBreak || blankText(out.last()))) out.removeAt(out.size - 1)
        while (out.isNotEmpty() && (out.first() === RtBreak || blankText(out.first()))) out.removeAt(0)
        (out.firstOrNull() as? RtText)?.let { out[0] = RtText(it.t.trimStart { c -> isJsSpace(c) }, it.marks) }
        (out.lastOrNull() as? RtText)?.let { out[out.size - 1] = RtText(it.t.trimEnd { c -> isJsSpace(c) }, it.marks) }
        return out
    }
    private val FENCE_CLOSE = Regex("^ {0,3}```[$JS_S]*\\z")
    private val FENCE_START = Regex("^ {0,3}```")
    private fun isLineTerminator(c: Char) = c == '\n' || c == '\r' || c == '\u2028' || c == '\u2029'
    /**
     * Linear scan equal to the old regex `^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*\z`: 1 to 6 hashes, blanks, then the shortest content
     * that leaves only `[ \t]*#*[ \t]*` after it. Returns (hash count, content) or null.
     */
    internal fun matchHeading(line: String): Pair<Int, String>? {
        if (line.any { isLineTerminator(it) }) return null
        var n = 0
        while (n < line.length && line[n] == '#') n++
        if (n < 1 || n > 6) return null
        var s = n
        while (s < line.length && (line[s] == ' ' || line[s] == '\t')) s++
        if (s == n) return null
        if (s == line.length) return if (s - n >= 2) Pair(n, line.substring(s - 1)) else null
        var e = line.length
        while (e > s && (line[e - 1] == ' ' || line[e - 1] == '\t')) e--
        while (e > s && line[e - 1] == '#') e--
        while (e > s && (line[e - 1] == ' ' || line[e - 1] == '\t')) e--
        return Pair(n, line.substring(s, maxOf(e, s + 1)))
    }
    /** Language of an opening fence line (``` plus optional blanks, language, blanks), or null. Linear form of the old FENCE_OPEN regex. */
    private fun matchFenceOpen(line: String): String? {
        var i = 0
        while (i < line.length && i < 3 && line[i] == ' ') i++
        if (!line.startsWith("```", i)) return null
        i += 3
        while (i < line.length && isJsSpace(line[i])) i++
        val start = i
        while (i < line.length && (line[i] in 'a'..'z' || line[i] in 'A'..'Z' || line[i] in '0'..'9' || line[i] == '_' || line[i] in "+#.-")) i++
        val language = line.substring(start, i)
        while (i < line.length && isJsSpace(line[i])) i++
        return if (i == line.length) language else null
    }
    /** LIST's tail was `.*\z`, so a line with a terminator never matches; checking first keeps the regex from backtracking over blanks. */
    private fun listFind(line: String): MatchResult? = if (line.any { isLineTerminator(it) }) null else LIST.find(line)
    private val HEADING_START = Regex("^#{1,6}[ \\t]")
    private val RULE = Regex("^ {0,3}([-*_])( *\\1){2,} *\\z")
    private val QUOTE_START = Regex("^ {0,3}>")
    private val QUOTE_STRIP = Regex("^ {0,3}> ?")
    private val LIST = Regex("^( *)([-*+]|\\d{1,9}[.)])[ \\t]+($DOT*)\\z")
    private val TASK = Regex("^\\[([ xX])][ \\t]+($DOT*)\\z")
    private fun itemOf(content: String): RtItem {
        val task = TASK.find(content)
        val inlines = trimInlines(parseInline(if (task != null) task.groupValues[2] else content))
        val blocks: MutableList<RtBlock> = if (inlines.isNotEmpty()) mutableListOf(RtParagraph(inlines)) else mutableListOf()
        return RtItem(if (task != null) task.groupValues[1] != " " else null, blocks)
    }
    private fun plainList(line: String): MatchResult? = listFind(line)?.takeIf { it.groupValues[1].length < 2 }
    /** The light subset (spec §5.3): paragraphs, breaks, emphasis, code, lists (one nesting level), quotes, fences, headings, links. */
    fun parseLight(source: String?, depth: Int = 0): RtDoc {
        val lines = (source ?: "").replace(Regex("\r\n?"), "\n").split('\n')
        val blocks = ArrayList<RtBlock>()
        var i = 0
        fun paragraph(text: String) { val inlines = trimInlines(parseInline(text)); if (inlines.isNotEmpty()) blocks.add(RtParagraph(inlines)) }
        while (i < lines.size) {
            val line = lines[i]
            if (jsTrim(line).isEmpty()) { i++; continue }
            val fence = matchFenceOpen(line)
            if (fence != null) {
                val body = ArrayList<String>(); i++
                while (i < lines.size && !FENCE_CLOSE.containsMatchIn(lines[i])) body.add(lines[i++])
                i++
                val text = body.joinToString("\n").trimEnd('\n')
                val language = fence
                if (jsTrim(text).isNotEmpty()) blocks.add(if (language.isNotEmpty()) RtCode(language.lowercase(), text) else RtCode(null, text))
                continue
            }
            val heading = matchHeading(line)
            if (heading != null) {
                val inlines = trimInlines(parseInline(heading.second))
                if (inlines.isNotEmpty()) blocks.add(RtHeading(minOf(maxOf(heading.first, 1), 3), inlines))
                i++; continue
            }
            if (RULE.containsMatchIn(line)) { if (blocks.isNotEmpty() && blocks.last() !== RtRule) blocks.add(RtRule); i++; continue }
            if (QUOTE_START.containsMatchIn(line)) {
                val body = ArrayList<String>()
                while (i < lines.size && QUOTE_START.containsMatchIn(lines[i])) body.add(lines[i++].replaceFirst(QUOTE_STRIP, ""))
                val inner: List<RtBlock> = if (depth < 4) parseLight(body.joinToString("\n"), depth + 1).blocks else listOf(RtParagraph(trimInlines(parseInline(body.joinToString("\n")))))
                if (inner.isNotEmpty()) blocks.add(RtQuote(inner))
                continue
            }
            val marker = plainList(line)
            if (marker != null) {
                val ordered = marker.groupValues[2].any { it in '0'..'9' }; val items = ArrayList<RtItem>()
                val start = if (ordered) marker.groupValues[2].takeWhile { it in '0'..'9' }.toInt() else 1
                while (i < lines.size) {
                    val current = listFind(lines[i])
                    if (current == null || current.groupValues[1].length >= 2 || current.groupValues[2].any { it in '0'..'9' } != ordered) break
                    val item = itemOf(current.groupValues[3])
                    i++
                    val nested = ArrayList<RtItem>()
                    var nestedOrdered: Boolean? = null
                    while (i < lines.size) {
                        val child = listFind(lines[i])
                        if (child == null || child.groupValues[1].length < 2) break
                        val childOrdered = child.groupValues[2].any { it in '0'..'9' }
                        if (nestedOrdered == null) nestedOrdered = childOrdered
                        if (childOrdered != nestedOrdered) break
                        nested.add(itemOf(child.groupValues[3])); i++
                    }
                    items.add(if (nested.isNotEmpty()) RtItem(item.checked, item.blocks + RtList(nestedOrdered == true, null, nested)) else item)
                }
                blocks.add(if (ordered && start != 1) RtList(ordered, start, items) else RtList(ordered, null, items))
                continue
            }
            val body = ArrayList<String>()
            while (i < lines.size && jsTrim(lines[i]).isNotEmpty() && !FENCE_START.containsMatchIn(lines[i]) && !HEADING_START.containsMatchIn(lines[i]) && !QUOTE_START.containsMatchIn(lines[i]) &&
                plainList(lines[i]) == null && !RULE.containsMatchIn(lines[i])) body.add(lines[i++])
            // The web parser never advances on a line that only looks like a fence or heading opener ("```a b", "# "); take it as text here.
            if (body.isEmpty()) body.add(lines[i++])
            paragraph(body.joinToString("\n"))
        }
        while (blocks.isNotEmpty() && blocks.last() === RtRule) blocks.removeAt(blocks.size - 1)
        return RtDoc(blocks)
    }
    /** Text without markup, for the single-line (docked) reply: the tree's words, blocks separated by a space. */
    fun plainText(doc: RtDoc): String {
        val parts = ArrayList<String>()
        fun inlines(items: List<RtInline>): String = items.joinToString("") { when (it) { is RtText -> it.t; is RtLink -> inlines(it.inlines); is RtMention -> it.label; RtBreak -> " " } }
        fun walk(items: List<RtBlock>) { for (block in items) when (block) {
            is RtHeading -> parts.add(inlines(block.inlines)); is RtParagraph -> parts.add(inlines(block.inlines))
            is RtList -> block.items.forEach { walk(it.blocks) }; is RtQuote -> walk(block.blocks); is RtCallout -> walk(block.blocks)
            is RtDetails -> { parts.add(inlines(block.summary)); walk(block.blocks) }; is RtCode -> parts.add(block.text)
            is RtColumns -> block.columns.forEach { walk(it) }; is RtRef -> parts.add(block.title)
            is RtTable, RtRule -> {}
        } }
        walk(doc.blocks)
        return parts.filter { it.isNotBlank() }.joinToString(" ")
    }
}

// ---------------------------------------------------------------------- inline walking (shared by the renderer and the plan)
/** Receives an inline run in order. The Compose renderer builds an AnnotatedString from it; the plan records text, styles and links. */
interface InlineSink {
    fun text(t: String, marks: List<String>)
    fun lineBreak()
    fun mention(kind: String, label: String)
    fun beginLink(url: String)
    /** [mismatchHost] is set when the link text names a different domain than the link opens; show it after the text. */
    fun endLink(url: String, mismatchHost: String?)
}
object RichInlines {
    /** Same text rule as web `plain()`: the words a link's label shows, with a space for anything else. */
    fun plain(items: List<RtInline>): String = items.joinToString("") { when (it) { is RtText -> it.t; is RtLink -> plain(it.inlines); is RtMention -> it.label; RtBreak -> " " } }
    private fun mismatch(url: String, label: String): String? {
        val host = RichText.linkHost(url); val claimed = RichText.claimedDomain(label)
        return if (claimed != null && host.isNotEmpty() && claimed != host && !host.endsWith(".$claimed")) host else null
    }
    /** Walks the inlines the way web `Inlines` renders them: unsafe links are shown as plain content, never as links. */
    fun walk(items: List<RtInline>, sink: InlineSink) {
        for (item in items) when (item) {
            RtBreak -> sink.lineBreak()
            is RtMention -> if (item.url != null && RichText.safeUrl(item.url) != null) { sink.beginLink(item.url); sink.mention(item.kind, item.label); sink.endLink(item.url, mismatch(item.url, item.label)) } else sink.mention(item.kind, item.label)
            is RtLink -> if (RichText.safeUrl(item.url) != null) { sink.beginLink(item.url); walk(item.inlines, sink); sink.endLink(item.url, mismatch(item.url, plain(item.inlines))) } else walk(item.inlines, sink)
            is RtText -> sink.text(item.t, item.marks)
        }
    }
}

// ---------------------------------------------------------------------- the plan
/** One thing the renderer draws, in drawing order. [kind] is heading, paragraph, item, quote, callout, details, code, table, rule, columns, column, ref or more. */
data class PlanRow(
    val kind: String, val depth: Int, val text: String = "", val level: Int = 0,
    /** Inline styles in [text]: bold, italic, strike, underline, code, link, mention. */
    val styles: Set<String> = emptySet(),
    /** Targets of the links drawn as links; each one passed [RichText.safeUrl]. */
    val links: List<String> = emptyList(),
    /** For `item`: the marker ("•", "3.") and, for task items, whether the box is ticked (always read-only). */
    val marker: String? = null, val checked: Boolean? = null, val readOnly: Boolean = false,
    val tone: String? = null, val language: String? = null, val lines: Boolean = false, val colouring: String? = null,
    val copy: Boolean = false, val collapsed: Boolean = false, val scrolls: Boolean = false,
    /** For `ref` with kind image: a chip that says the image is not loaded. [loadsImage] is always false. */
    val image: Boolean = false, val loadsImage: Boolean = false, val refKind: String? = null, val columns: Int = 0, val rows: Int = 0)

/** What the Compose renderer draws for a tree, without Compose. The renderer walks the same tree with the same [InlineSink] rules. */
object RichTextPlan {
    private class Recorder : InlineSink {
        val text = StringBuilder(); val styles = LinkedHashSet<String>(); val links = ArrayList<String>()
        override fun text(t: String, marks: List<String>) { text.append(t); styles.addAll(marks) }
        override fun lineBreak() { text.append('\n') }
        override fun mention(kind: String, label: String) { text.append(label); styles.add("mention") }
        override fun beginLink(url: String) { styles.add("link"); links.add(url) }
        override fun endLink(url: String, mismatchHost: String?) { if (mismatchHost != null) text.append(" ($mismatchHost)") }
    }
    private fun inline(items: List<RtInline>): Recorder = Recorder().also { RichInlines.walk(items, it) }
    fun of(doc: RtDoc, moreHint: String? = null): List<PlanRow> {
        val rows = ArrayList<PlanRow>()
        blocks(doc.blocks, 0, rows)
        val cut = (doc.truncatedBlocks ?: 0) + if ((doc.truncatedChars ?: 0) > 0) 1 else 0
        if (cut > 0) rows.add(PlanRow("more", 0, moreText(doc, moreHint)))
        return rows
    }
    fun moreText(doc: RtDoc, moreHint: String?): String =
        RichText.label("more").replace("{count}", if ((doc.truncatedBlocks ?: 0) > 0) "${doc.truncatedBlocks} blocks" else "${doc.truncatedChars ?: 0} characters") + (if (moreHint != null) " · $moreHint" else "")
    fun code(text: String, language: String?, lines: Boolean = false, more: Int = 0): List<PlanRow> =
        listOf(PlanRow("code", 0, text, language = language, lines = lines, colouring = RichText.codeKind(language), copy = true, scrolls = true)) +
            if (more > 0) listOf(PlanRow("more", 0, RichText.label("moreLines").replace("{count}", more.toString()))) else emptyList()
    private fun blocks(items: List<RtBlock>, depth: Int, rows: MutableList<PlanRow>) { for (block in items) block(block, depth, rows) }
    private fun block(block: RtBlock, depth: Int, rows: MutableList<PlanRow>) {
        when (block) {
            is RtHeading -> inline(block.inlines).let { rows.add(PlanRow("heading", depth, it.text.toString(), level = block.level.coerceIn(1, 3), styles = it.styles, links = it.links)) }
            is RtParagraph -> inline(block.inlines).let { rows.add(PlanRow("paragraph", depth, it.text.toString(), styles = it.styles, links = it.links)) }
            is RtList -> block.items.forEachIndexed { index, item ->
                val task = item.checked != null
                val marker = if (task) null else if (block.ordered) "${(block.start ?: 1) + index}." else "•"
                rows.add(PlanRow("item", depth, marker = marker, checked = item.checked, readOnly = task))
                blocks(item.blocks, depth + 1, rows)
            }
            is RtQuote -> { rows.add(PlanRow("quote", depth)); blocks(block.blocks, depth + 1, rows) }
            is RtCallout -> { rows.add(PlanRow("callout", depth, tone = block.tone)); blocks(block.blocks, depth + 1, rows) }
            is RtDetails -> { inline(block.summary).let { rows.add(PlanRow("details", depth, it.text.toString(), styles = it.styles, links = it.links, collapsed = true)) }; blocks(block.blocks, depth + 1, rows) }
            is RtCode -> rows.add(PlanRow("code", depth, block.text, language = block.language, lines = block.lines == true, colouring = RichText.codeKind(block.language), copy = true, scrolls = true))
            is RtTable -> {
                val cells = (listOf(block.header).filter { it.isNotEmpty() } + block.rows).map { row -> row.map { inline(it) } }
                rows.add(PlanRow("table", depth, cells.joinToString("\n") { row -> row.joinToString(" | ") { it.text.toString() } }, styles = cells.flatten().flatMap { it.styles }.toSet(), links = cells.flatten().flatMap { it.links },
                    scrolls = true, columns = maxOf(block.header.size, block.rows.maxOfOrNull { it.size } ?: 0), rows = block.rows.size))
            }
            RtRule -> rows.add(PlanRow("rule", depth))
            is RtColumns -> { rows.add(PlanRow("columns", depth, columns = block.columns.size)); block.columns.forEach { column -> rows.add(PlanRow("column", depth + 1)); blocks(column, depth + 2, rows) } }
            is RtRef -> {
                val image = block.kind == "image"
                val label = if (image) "${block.title} · ${RichText.label("imageNotLoaded")}" else block.title
                val linked = !image && block.url != null && RichText.safeUrl(block.url) != null
                rows.add(PlanRow("ref", depth, label, refKind = block.kind, image = image, loadsImage = false, links = if (linked) listOf(block.url!!) else emptyList()))
            }
        }
    }
    /** The light text a card shows (notes, replies): parsed here, then planned like any tree. */
    fun light(text: String): List<PlanRow> = of(RichText.parseLight(text))
}
