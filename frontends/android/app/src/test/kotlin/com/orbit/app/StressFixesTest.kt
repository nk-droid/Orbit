package com.orbit.app
import kotlinx.serialization.json.*
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

/** Rules R2 to R11 and A1 to A5 of the stress-fixes round. */
class StressFixesTest {
    private val zone = ZoneId.of("Europe/Berlin")
    private val now = Instant.parse("2026-06-01T10:00:00Z")
    private val internalNames = Regex("dueLocal|utcOffset|delayMinutes|argumentsJson|paramsJson|DateTimeException|JSONObject|out of range|Exception", RegexOption.IGNORE_CASE)
    private fun refused(block: () -> Unit): String = try { block(); fail("expected a refusal"); "" } catch (e: IllegalArgumentException) { e.message!! }

    // ---- R2 and R3
    @Test fun dueTimeMoreThanSixtySecondsAgoIsRefused() {
        assertEquals("That time has already passed. Ask the user for a time in the future.", refused { DeviceTime.checkDue(now.minusSeconds(61), now) })
        DeviceTime.checkDue(now.minusSeconds(60), now); DeviceTime.checkDue(now, now); DeviceTime.checkDue(now.plusSeconds(1), now)
    }
    @Test fun dueTimeAfterYear9999IsRefusedAndNeverFormattedWithFiveDigits() {
        assertEquals("That date is too far in the future.", refused { DeviceTime.checkDue(DeviceTime.MAX_DUE.plusSeconds(1), now) })
        DeviceTime.checkDue(DeviceTime.MAX_DUE, now)
        assertEquals("That date is too far in the future.", refused { DeviceTime.resolveLocal("9999-12-31T23:59:59", zone = ZoneId.of("Etc/GMT+12")) })
        for (instant in listOf(Instant.MAX, Instant.parse("+10000-01-01T00:00:00Z"), DeviceTime.MAX_DUE.plusSeconds(86_400))) {
            assertFalse(DeviceTime.canonical(instant), DeviceTime.canonical(instant).contains("+"))
            assertTrue(DeviceTime.canonical(instant).startsWith("9999-12-31T23:59:59"))
            assertFalse(DeviceTime.local(instant, zone).contains("+010000"))
        }
        assertEquals("0001-01-01T00:00:00.000Z", DeviceTime.canonical(Instant.MIN))
    }
    // ---- R4
    @Test fun messagesNameNoInternalFieldsOrExceptions() {
        val bad = listOf(
            { DeviceTime.schedule(delayMinutes = -5.0, now = now, zone = zone) }, { DeviceTime.schedule(delayMinutes = Double.NaN, now = now, zone = zone) },
            { DeviceTime.schedule(delayMinutes = 0.0, now = now, zone = zone) }, { DeviceTime.schedule(dueLocal = "2026-02-30T10:00", zone = zone) },
            { DeviceTime.schedule(dueLocal = "tomorrow", zone = zone) }, { DeviceTime.schedule(dueLocal = "2026-06-01T10:00", delayMinutes = 5.0, zone = zone) },
            { DeviceTime.schedule(utcOffset = "+01:00", zone = zone) }, { DeviceTime.schedule(dueLocal = "2026-06-01T10:00", utcOffset = "+99:00", zone = zone) },
            { DeviceTime.schedule(dueLocal = "2026-10-25T02:30", utcOffset = "+05:00", zone = zone) }, { DeviceTime.schedule(dueLocal = "2026-10-25T02:30", zone = zone) },
        )
        for (call in bad) { val message = refused { call() }; assertFalse(message, internalNames.containsMatchIn(message)) }
        assertEquals("Use a positive number of minutes.", refused { DeviceTime.schedule(delayMinutes = -1.0, now = now, zone = zone) })
        assertEquals("Use a positive number of minutes.", refused { DeviceTime.schedule(delayMinutes = Double.POSITIVE_INFINITY, now = now, zone = zone) })
        assertEquals("That date doesn't exist.", refused { DeviceTime.schedule(dueLocal = "2026-02-30T10:00", zone = zone) })
        assertEquals("That date doesn't exist.", refused { DeviceTime.schedule(dueLocal = "2026-13-01T10:00", zone = zone) })
        assertEquals("That time zone offset isn't valid.", refused { DeviceTime.schedule(dueLocal = "2026-06-01T10:00", utcOffset = "+14:30", zone = zone) })
    }
    @Test fun utcOffsetsAcceptZColonAndCompactForms() {
        assertEquals(java.time.ZoneOffset.UTC, DeviceTime.parseOffset("Z"))
        assertEquals(3600, DeviceTime.parseOffset("+01:00").totalSeconds); assertEquals(3600, DeviceTime.parseOffset("+0100").totalSeconds)
        assertEquals(-19_800, DeviceTime.parseOffset("-05:30").totalSeconds); assertEquals(14 * 3600, DeviceTime.parseOffset("+14:00").totalSeconds); assertEquals(-14 * 3600, DeviceTime.parseOffset("-1400").totalSeconds)
        for (bad in listOf("", "z", "+1", "+01", "+1:00", "+15:00", "+14:01", "+01:60", "+01:00:30", "UTC", "01:00", "+٠١:٠٠", "+01:0")) assertEquals(bad, "That time zone offset isn't valid.", refused { DeviceTime.parseOffset(bad) })
    }
    @Test fun scheduleStillResolvesAGoodLocalTimeWithItsOffset() {
        val summer = DeviceTime.schedule(dueLocal = "2026-07-01T09:00", utcOffset = "+0200", zone = zone)
        assertEquals(Instant.parse("2026-07-01T07:00:00Z"), summer)
        assertEquals(Instant.parse("2026-10-25T00:30:00Z"), DeviceTime.schedule(dueLocal = "2026-10-25T02:30", utcOffset = "+02:00", zone = zone))
    }
    @Test fun plainMessagesKeepOwnTextAndHideLibraryExceptions() {
        assertEquals("Use a positive number of minutes.", Plain.of(IllegalArgumentException("Use a positive number of minutes.")))
        val refusal = "This phone can’t run it on the device, and using the cloud is turned off in Settings."
        assertEquals(refusal, Plain.of(HybridTask.Failure("local_unavailable", refusal), "fallback"))
        assertEquals("fallback", Plain.of(java.time.DateTimeException("Invalid value for MonthOfYear (valid values 1 - 12): 13"), "fallback"))
        assertEquals("fallback", Plain.of(org.json.JSONException("JSONObject[\"action\"] not found."), "fallback"))
        assertEquals("fallback", Plain.of(NumberFormatException("For input string"), "fallback"))
        assertEquals("fallback", Plain.of(IllegalStateException("Field dueLocal is wrong"), "fallback"))
        assertEquals("fallback", Plain.of(IllegalArgumentException("value out of range"), "fallback"))
        assertEquals("fallback", Plain.of(java.io.IOException("Unable to resolve host"), "fallback"))
    }
    // ---- R5
    @Test fun invisibleTextCountsAsEmpty() {
        for (blank in listOf("", "   ", "\u200B", "\u200D\u200E", "\u3164", "\u115F\u1160", "\uFFA0", " \u3164 \u200B\u00A0\t\n", "\u2060\uFEFF", "\u202E")) assertTrue(blank.map { it.code.toString(16) }.toString(), TextRules.isBlank(blank))
        for (text in listOf("a", " a ", "\u3164x", "😀")) assertFalse(text, TextRules.isBlank(text))
        assertEquals("x", TextRules.trim("\u3164\u200B x \u200D"))
    }
    @Test fun lengthCountsCodePointsAndTruncationKeepsPairsAndGraphemes() {
        val emoji = "😀".repeat(2000)
        assertEquals(2000, TextRules.length(emoji)); assertEquals(4000, emoji.length)
        assertEquals("😀".repeat(3), TextRules.take(emoji, 3))
        for (n in 1..6) TextRules.take("a😀b😀c😀", n).let { cut -> assertFalse(cut, cut.lastOrNull()?.isHighSurrogate() == true); assertEquals(cut, cut, String(cut.toByteArray(Charsets.UTF_8), Charsets.UTF_8)) }
        val family = "👨‍👩‍👧"
        val cut = TextRules.take("ab$family$family", 4)
        assertTrue(cut, cut == "ab" || cut == "ab$family"); assertFalse(cut.endsWith("\u200D"))
        assertEquals("abc", TextRules.take("abc", 10))
        assertEquals("😀😀", TextRules.takeLast("a😀😀", 2))
        assertFalse(TextRules.takeLast("😀😀😀", 3).startsWith("\uDE00"))
    }
    @Test fun reminderAndCardTextUseTheSameRules() {
        assertTrue(runCatching { CardRequest.parse(buildJsonObject { put("kind", "note"); put("title", "\u200B"); put("body", "x") }) }.isFailure)
        val emojiTitle = "😀".repeat(120)
        assertEquals(emojiTitle, CardRequest.parse(buildJsonObject { put("kind", "note"); put("title", emojiTitle); put("body", "x") }).title)
        assertTrue(runCatching { CardRequest.parse(buildJsonObject { put("kind", "note"); put("title", "😀".repeat(121)); put("body", "x") }) }.isFailure)
    }
    // ---- R6
    @Test fun filePreviewsAreStrict() {
        fun parse(json: String) = GoogleModel.filePreview(Json.parseToJsonElement(json))
        val ok = parse("""{"previewId":"p1","name":"a.pdf","kind":"pdf","size":1234}""")!!
        assertEquals(1234L, ok.size); assertEquals("pdf", ok.kind)
        assertNull(parse("""{"previewId":42,"name":"a"}""")); assertNull(parse("""{"previewId":true}""")); assertNull(parse("""{"previewId":"  "}""")); assertNull(parse("""{"previewId":null}""")); assertNull(parse("""{"previewId":["x"]}"""))
        for (size in listOf("-1", "1.5", "1e16", "1000000000000001", "\"12\"", "null", "true", "[1]", "{}")) assertNull(size, parse("""{"previewId":"p","size":$size}""")!!.size)
        assertEquals(1_000_000_000_000_000L, parse("""{"previewId":"p","size":1e15}""")!!.size); assertEquals(0L, parse("""{"previewId":"p","size":0}""")!!.size)
        assertEquals("other", parse("""{"previewId":"p","kind":"video"}""")!!.kind); assertEquals("other", parse("""{"previewId":"p","kind":7}""")!!.kind); assertEquals("other", parse("""{"previewId":"p"}""")!!.kind)
        assertEquals("invoicepdf.exe", parse("{\"previewId\":\"p\",\"name\":\"invoice\u202Epdf.exe\u200B\"}")!!.name)
        assertEquals("ab", parse("{\"previewId\":\"p\",\"name\":\"\u2066a\u200E\u200Fb\u2069\u200D\"}")!!.name)
        val file = Json.parseToJsonElement("""{"kind":"file","name":"x\u202Ey.pdf"}""")
        assertEquals("xy.pdf", GoogleModel.viewTitle(file.jsonObject))
        val mail = Json.parseToJsonElement("""{"files":[{"messageId":"m","attachmentId":"a","name":"n\u200B.txt","size":-5},{"messageId":1,"attachmentId":"a"}]}""")
        val files = GoogleModel.mailFiles(mail); assertEquals(1, files.size); assertEquals("n.txt", files[0].name); assertNull(files[0].size)
    }
    // ---- R7
    @Test fun oneUrlRuleForEveryAndroidCheck() {
        val good = listOf("https://example.com", "HTTP://Example.com/a?b=c#d", "http://my_host.example:8080/x", "https://localhost:1", "https://example.com:65535/", "https://[::1]:8443/x", "https://xn--bcher-kva.example/x", "https://bücher.example/")
        for (url in good) { assertEquals(url, UrlRules.safe(url)); assertEquals(url, RichText.safeUrl(url)); assertEquals(url, BrowserSessionModel.safeWebUrl(url)) }
        val bad = listOf("https:evil.com", "https:/evil.com", "HTTPS:evil.com", "http:", "https://", "https:///x", "https://example.com:99999", "https://example.com:0", "https://example.com:", "https://example.com:65536",
            "https://user:pw@example.com", "https://exa mple.com", "https://example.com/a b", "https://example.com/\nx", "https://example.com/\u0007", "https://example.com\u202E/", "https://exa\u200Bmple.com", "https://example.com/\u2066", "https://example.com/\u200F",
            "ftp://example.com", "javascript:alert(1)", "file:///etc/passwd", "//example.com", "example.com", "", "   ", "https://example.com/" + "a".repeat(2048), "https://.", "https://exa\\mple.com")
        for (url in bad) { assertNull(url, UrlRules.safe(url)); assertNull(url, RichText.safeUrl(url)); assertNull(url, BrowserSessionModel.safeWebUrl(url)) }
        assertNotNull(UrlRules.safe("https://example.com/" + "a".repeat(2048 - 20))); assertNull(UrlRules.safe(null))
        for (url in listOf("https://", "https://[", "https://[::1", "https://[]/", "https://a b", "http://%", "https://\u0000")) assertNull(url, UrlRules.safe(url))
    }
    @Test fun chromeDestinationRefusesWithoutThrowingUriErrors() {
        for (url in listOf("https:evil.com", "https:/evil.com", "https://example.com:99999", "https://exa{mple.com", "https://example.com/|{}", "https://example.com/a\"b", "https://example.com/<", "http://", "https://exa mple.com", "javascript:alert(1)", "https://u:p@example.com")) {
            try { ChromeDestination.resolve("open", url) ; if (url.contains("{") && !url.startsWith("https://exa{")) { /* path chars are escaped or refused, never thrown as URISyntaxException */ } }
            catch (e: IllegalArgumentException) { assertFalse(url, e.message!!.contains("Illegal") || e.message!!.contains("URI")) }
            catch (e: Exception) { fail("$url threw ${e::class.java}") }
        }
        assertEquals("https://example.com/path?a=1", ChromeDestination.resolve("open", "HTTPS://example.com/path?a=1"))
        assertEquals("https://my_host.example/", ChromeDestination.resolve("open", "my_host.example/"))
        assertEquals("https://github.com", ChromeDestination.resolve("open", "github.com"))
        assertEquals("http://localhost:8000", ChromeDestination.resolve("open", "http://localhost:8000"))
        assertEquals("https://localhost:8000", ChromeDestination.resolve("open", "localhost:8000"))
        assertThrows(IllegalArgumentException::class.java) { ChromeDestination.resolve("open", "https:evil.com") }
        assertThrows(IllegalArgumentException::class.java) { ChromeDestination.resolve("open", "https://example.com:99999") }
        assertThrows(IllegalArgumentException::class.java) { ChromeDestination.resolve("search", query = "\u200B \u3164") }
    }
    @Test fun deviceCommandUrlsUseTheSameRule() {
        assertEquals("https://example.com/a", DeviceCommandModel.checkedUrl("https://example.com/a"))
        assertEquals("https://example.com", DeviceCommandModel.checkedUrl("example.com"))
        assertEquals("https://example.com:8080/a?b=https://x.example#c", DeviceCommandModel.checkedUrl("example.com:8080/a?b=https://x.example#c"))
        for (bad in listOf("https:evil.com", "https:/evil.com", "javascript:1", "javascript:alert(1.5)", "mailto:a@b.example", "tel:123", "data:text/html,a.b", "example", "user@example.com", ".com", "example.com:99999", "https://example.com:99999", "")) assertThrows(bad, IllegalArgumentException::class.java) { DeviceCommandModel.checkedUrl(bad) }
    }
    // ---- R8
    @Test fun composerCounterLimitAndRestore() {
        assertNull(Composer.counter("a".repeat(1799))); assertEquals("1800/2000", Composer.counter("a".repeat(1800))); assertEquals("1950/2000", Composer.counter("a".repeat(1950)))
        assertEquals("2001/2000", Composer.counter("a".repeat(2001)))
        assertEquals("1900/2000", Composer.counter("😀".repeat(1900)))
        assertFalse(Composer.overLimit("a".repeat(2000))); assertTrue(Composer.overLimit("a".repeat(2001))); assertFalse(Composer.overLimit("😀".repeat(2000))); assertTrue(Composer.overLimit("😀".repeat(2001)))
        assertEquals(Composer.TOO_LONG, Composer.problem("a".repeat(2001))); assertNull(Composer.problem("hello")); assertEquals("", Composer.problem("  \u200B ")); assertEquals("", Composer.problem(""))
        assertEquals("That message is longer than 2000 characters. Shorten it and send it again.", Composer.TOO_LONG)
        // A failed send restores the text only into an empty box; typed text is never merged with it.
        assertEquals("first", Composer.restore("", "first")); assertEquals("second", Composer.restore("second", "first"))
    }
    // ---- R9
    @Test fun endPhrasesIgnoreTrailingPunctuationAndQuotes() {
        for (text in listOf("goodbye.”", "Goodbye!", "goodbye,", "goodbye’", "goodbye'", "goodbye\"", "“Goodbye.”", "'goodbye!'", "Goodbye!!!", "goodbye .", "goodbye…", "  GOODBYE.\u200B ", "that’s all.”", "Thanks, that's all!")) assertTrue(text, isEndPhrase(text))
        for (text in listOf("goodbye to my old job.", "goodbye, John", "say goodbye!", "...", "”", "stop.")) assertFalse(text, isEndPhrase(text))
        assertEquals("Conversation ended. Type or tap the mic to start again.", VoiceViewModel.ENDED)
    }
    // ---- R10
    @Test fun checklistItemsAcceptWholeNumbersOnly() {
        assertEquals(1, checklistIndex(2, 3)); assertEquals(1, checklistIndex(2.0, 3)); assertEquals(1, checklistIndex(2L, 3)); assertEquals(1, checklistIndex(java.math.BigDecimal("2.0"), 3)); assertEquals(1, checklistIndex(2.0f, 3))
        for (bad in listOf<Any?>(2.5, Double.NaN, Double.POSITIVE_INFINITY, -1, -2.0, 0, 0.0, "2", "two", null, true, 4, 4.0, 1e12, java.math.BigDecimal("2.5"), JSONObject.NULL)) assertNull(bad.toString(), checklistIndex(bad, 3))
    }
    // ---- R11
    @Test fun upcomingListSkipsCancelledAndCompleted() {
        val status = mapOf("a" to "pending", "b" to "cancelled", "c" to "completed", "d" to "pending")
        assertEquals(listOf("a", "d"), listedReminderIds(listOf("a", "b", "c", "d", "gone"), status, false))
        assertEquals(listOf("a", "b", "c", "d"), listedReminderIds(listOf("a", "b", "c", "d", "gone"), status, true))
    }
    // ---- A1
    private fun card(vararg pairs: Pair<String, Any?>) = JSONObject().also { o -> pairs.forEach { (k, v) -> o.put(k, v) } }
    private fun note(title: String) = card("kind" to "note", "title" to title, "body" to "Body")
    @Test fun aCardIsReportedDisplayedOnlyWhenItIsOnTheStage() {
        val store = TaskCardStore()
        val first = store.present(card("kind" to "checklist", "title" to "Plan", "body" to "Steps", "items" to JSONArray(listOf("one", "two"))))
        assertEquals(first.toString(), "displayed", first.getString("status")); assertTrue(first.getBoolean("shown"))
        assertEquals(1, store.cards.size); assertTrue(store.isShown(store.cards[0].id))
        val chart = store.present(card("kind" to "chart", "title" to "Sales", "body" to "Q1", "chart" to JSONObject("""{"type":"bar","dataKind":"illustrative","labels":["a","b"],"series":[{"name":"s","values":[1,2]}]}""")))
        assertEquals(chart.toString(), "displayed", chart.getString("status")); assertEquals(2, store.cards.size)
        store.cards.forEach { assertTrue(store.isShown(it.id)) }
    }
    @Test fun aMaximizedCardDoesNotHideANewCardBehindAFalseSuccess() {
        val store = TaskCardStore()
        store.present(note("Old")); val old = store.cards[0].id
        store.maximize(old); assertEquals(old, store.maximizedId)
        val result = store.present(note("New"))
        assertEquals(result.toString(), "displayed", result.getString("status"))
        val shown = store.cards.first { it.title == "New" }
        assertTrue("a card reported as displayed must be drawn", store.isShown(shown.id)); assertNull(store.maximizedId)
    }
    @Test fun aRefusedCardIsAnErrorAndAddsNothing() {
        val store = TaskCardStore()
        val cases = listOf(
            card("kind" to "poem", "title" to "T", "body" to "B"), card("kind" to "note", "title" to "", "body" to "B"), card("kind" to "note", "title" to "T"),
            card("kind" to "checklist", "title" to "T", "body" to "B"), card("kind" to "note", "title" to "T", "body" to "B", "items" to JSONArray(listOf("x"))),
            card("kind" to "chart", "title" to "T", "body" to "B"), card("kind" to "chart", "title" to "T", "body" to "B", "chart" to JSONObject("""{"type":"bar"}""")),
            card("kind" to "note", "title" to "T", "body" to "B", "extra" to 1), card("kind" to "note", "title" to "\u200B\u3164", "body" to "B"),
            card("kind" to "checklist", "title" to "T", "body" to "B", "items" to "one"), card("kind" to "checklist", "title" to "T", "body" to "B", "items" to JSONArray(List(13) { "i$it" })),
        )
        for (args in cases) {
            val result = store.present(args)
            assertEquals(args.toString() + " -> " + result, "error", result.getString("status")); assertFalse(result.getBoolean("shown"))
            assertFalse(result.toString(), internalNames.containsMatchIn(result.getString("error"))); assertTrue(result.getString("error").isNotBlank())
        }
        assertTrue(store.cards.isEmpty())
    }
    @Test fun aFullDeckIsAnErrorNotASuccess() {
        val store = TaskCardStore()
        repeat(CardRules.HARD_MAX) { assertEquals("displayed", store.present(note("Card $it")).getString("status")) }
        val result = store.present(note("One too many"))
        assertEquals(result.toString(), "error", result.getString("status")); assertFalse(result.getBoolean("shown"))
        assertTrue(result.getString("error"), result.getString("error").contains("No card was added"))
        assertEquals(CardRules.HARD_MAX, store.cards.size); assertTrue(store.cards.none { it.title == "One too many" })
        store.cards.forEach { assertTrue(store.isShown(it.id)) }
    }
    // ---- A4
    @Test fun workspaceArgumentsJsonIsParsedBeforeAnyRequest() {
        fun args(json: String) = Json.parseToJsonElement(json).jsonObject
        GoogleModel.checkWorkspaceArgs(args("""{"operation":"call","toolName":"t","argumentsJson":"{\"a\":1}"}"""))
        GoogleModel.checkWorkspaceArgs(args("""{"operation":"call","toolName":"t","argumentsJson":"{}"}"""))
        for (bad in listOf("\"{not json\"", "\"[1,2]\"", "\"42\"", "\"null\"", "\"\"", "{\"a\":1}", "5", "null", "true", "[1]")) {
            val message = refused { GoogleModel.checkWorkspaceArgs(args("""{"operation":"call","toolName":"t","argumentsJson":$bad}""")) }
            assertFalse(message, internalNames.containsMatchIn(message))
        }
        refused { GoogleModel.checkWorkspaceArgs(args("""{"operation":"intent","intent":"${GoogleModel.intentNames.first()}","paramsJson":"nope"}""")) }
    }
    // ---- A5
    @Test fun aRouteWithoutNamesOrDurationIsTitledRoute() {
        fun title(json: String) = GoogleModel.mapsCardTitle("route", Json.parseToJsonElement(json).jsonObject)
        assertEquals("Route", title("""{"kind":"route"}""")); assertEquals("Route", title("""{"kind":"route","duration":""}""")); assertEquals("Route", title("""{"kind":"route","duration":"  \u200B"}"""))
        assertEquals("Route", title("""{"kind":"route","duration":null,"origin":"","destination":""}""")); assertEquals("Route · 12 min", title("""{"kind":"route","duration":"12 min"}"""))
        assertEquals("Weather", GoogleModel.mapsCardTitle("weather", JsonObject(emptyMap()))); assertEquals("Places", GoogleModel.mapsCardTitle("places", JsonObject(emptyMap())))
        val store = TaskCardStore(); store.recordGoogle("route", "", JsonObject(emptyMap())); store.recordGoogle("route", " \u200B", JsonObject(emptyMap()))
        assertEquals(listOf("Route", "Route"), store.cards.map { it.title })
    }
    @Test fun googleEmptyStateUsesTheBackendTextOrTheFallback() {
        val parse = { raw: String -> kotlinx.serialization.json.Json.parseToJsonElement(raw) }
        assertEquals("No matching files.", GoogleModel.emptyText(parse("{\"kind\":\"rows\",\"rows\":[],\"empty\":\"No matching files.\"}"), "Nothing to show."))
        assertEquals("Nothing to show.", GoogleModel.emptyText(parse("{\"kind\":\"rows\",\"rows\":[]}"), "Nothing to show."))
        assertEquals("No messages.", GoogleModel.emptyText(parse("{\"empty\":\"  \"}"), "No messages."))
        assertEquals("No messages.", GoogleModel.emptyText(parse("{\"empty\":{\"x\":1}}"), "No messages."))
    }
}
