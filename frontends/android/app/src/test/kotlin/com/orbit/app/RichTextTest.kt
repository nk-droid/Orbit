package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File

/**
 * Replays shared/fixtures/rich-text-light.json (light markdown, `input` -> `doc`) and shared/fixtures/rich-text.json (backend-written
 * trees, rendered through [RichTextPlan]) as web scripts/check-rich-text.mjs does. The plan is what the Compose renderer draws.
 */
class RichTextTest {
    private val light = Json.parseToJsonElement(File(System.getProperty("orbit.richTextLight")).readText()).jsonObject.getValue("vectors").jsonArray.map { it.jsonObject }
    private val cases = Json.parseToJsonElement(File(System.getProperty("orbit.richText")).readText()).jsonObject.getValue("cases").jsonArray.map { it.jsonObject }
    private fun case(name: String) = cases.first { it.getValue("name").jsonPrimitive.content == name }
    private fun doc(case: JsonObject) = RichText.docOf(case.getValue("doc"))!!
    private fun plan(name: String) = RichTextPlan.of(doc(case(name)))
    private fun str(o: JsonObject, key: String) = o.getValue(key).jsonPrimitive.content

    @Test fun everyLightVectorParsesToExactlyItsTree() {
        assertTrue(light.size >= 30)
        for (vector in light) assertEquals(str(vector, "name") + " <" + str(vector, "input") + ">", vector.getValue("doc"), RichText.toJson(RichText.parseLight(str(vector, "input"))))
    }
    @Test fun lightParserNeverHangsOrThrowsOnOddLines() {
        for (input in listOf("# ", "```a b", "#######", ">", "- ", "1.", "***", "[](", "[a](", "_ _", "\\", "`", "~~", "* * *", "\u0000", "\ud83d")) RichText.parseLight(input)
        assertEquals(1, RichText.parseLight("# ").blocks.size)
    }
    private fun timed(label: String, input: String, limitMs: Long = 1000) {
        val start = System.nanoTime(); RichText.parseLight(input)
        val ms = (System.nanoTime() - start) / 1_000_000
        assertTrue("$label took $ms ms", ms < limitMs)
    }
    @Test fun pathologicalInputsParseInLinearTime() {
        timed("heading spaces", "#" + " ".repeat(100_000) + "x")
        timed("heading hashes", "# " + "#".repeat(100_000) + " x")
        timed("heading tabs", "# " + "\t".repeat(100_000))
        timed("fence blanks", "```" + " ".repeat(100_000) + "!")
        timed("list blanks", "- " + " ".repeat(100_000) + "\u2028")
        timed("unclosed bold", "**a".repeat(35_000))
        timed("unclosed italic", "*a".repeat(50_000))
        timed("unclosed underscore", " _a".repeat(35_000))
        timed("unclosed strike", "~~a".repeat(35_000))
        timed("unclosed mixed", "***a __b ~~c *d _e ".repeat(5_000))
        timed("many lines", "# h\n- x\n**y\n".repeat(10_000))
    }
    @Test fun headingScanMatchesTheOldRegex() {
        val old = Regex("^(#{1,6})[ \\t]+([^\\n\\r\\u2028\\u2029]+?)[ \\t]*#*[ \\t]*\\z")
        val alphabet = listOf("#", " ", "\t", "a", "\r", "\u2028")
        val random = java.util.Random(7)
        repeat(20_000) {
            val line = (0 until random.nextInt(14)).joinToString("") { alphabet[random.nextInt(alphabet.size)] }
            val expected = old.find(line)?.let { Pair(it.groupValues[1].length, it.groupValues[2]) }
            assertEquals("<" + line.replace("\t", "\\t") + ">", expected, RichText.matchHeading(line))
        }
    }
    @Test fun headingLevelStaysWithinOneToThree() {
        for (n in 1..9) {
            val doc = RichText.parseLight("#".repeat(n) + " Title")
            val block = doc.blocks.first()
            if (n <= 6) assertTrue(block is RtHeading && block.level == minOf(n, 3)) else assertTrue(block is RtParagraph)
        }
    }
    @Test fun everyBackendCaseRoundTripsThroughTheTreeModel() {
        assertTrue(cases.size >= 15)
        for (case in cases) assertEquals(str(case, "name"), case.getValue("doc"), RichText.toJson(doc(case)))
    }
    @Test fun noCaseDrawsAnUnsafeLinkOrLoadsAnImageAndHeadingsStayWithinThreeSizes() {
        for (case in cases) {
            val rows = RichTextPlan.of(doc(case))
            for (row in rows) {
                for (link in row.links) assertNotNull(str(case, "name") + ": " + link, RichText.safeUrl(link))
                assertFalse(row.loadsImage)
                if (row.image) assertTrue("an image is a chip with no link: " + row.text, row.links.isEmpty() && row.text.endsWith(RichText.label("imageNotLoaded")))
                if (row.kind == "heading") assertTrue(row.level in 1..3)
                if (row.kind == "item" && row.checked != null) assertTrue("task boxes are read-only", row.readOnly)
                if (row.kind == "code") assertTrue("code has Copy", row.copy)
                assertFalse(row.text.contains("javascript:"))
            }
        }
        val unsafe = plan("links: safe, unsafe and relative").flatMap { it.links }
        assertEquals(listOf("https://example.com", "mailto:ada@example.com", "https://auto.example", "https://bare.example/path"), unsafe)
        assertEquals("headings 1 to 3 only", listOf(1, 2, 3), plan("headings and emphasis").filter { it.kind == "heading" }.map { it.level })
    }
    @Test fun theEmailKeepsItsQuotedHistoryCollapsedAndShowsTheImageAsAChip() {
        val rows = plan("email HTML")
        val quoted = rows.filter { it.kind == "details" }
        assertEquals(listOf("Quoted text", "Quoted text"), quoted.map { it.text }); assertTrue(quoted.all { it.collapsed })
        val image = rows.single { it.kind == "ref" }
        assertTrue(image.image && !image.loadsImage && image.text == "Q3 chart · Image not loaded" && image.links.isEmpty())
        assertEquals("the revenue table scrolls sideways", 1, rows.count { it.kind == "table" && it.scrolls })
        assertTrue(rows.none { it.links.any { link -> link.startsWith("javascript") } })
    }
    @Test fun theNotionPageHasTwoCalloutsColumnsATaskListAndChips() {
        val rows = plan("Notion page envelope")
        assertEquals(listOf("alert", "ok"), rows.filter { it.kind == "callout" }.map { it.tone })
        assertEquals(1, rows.count { it.kind == "columns" }); assertEquals(2, rows.count { it.kind == "column" })
        assertTrue(rows.any { it.kind == "details" && it.collapsed && it.text == "Open questions" })
        assertEquals(listOf(true, false, false), rows.filter { it.kind == "item" && it.checked != null }.map { it.checked })
        assertTrue(rows.filter { it.kind == "ref" }.map { it.refKind }.containsAll(listOf("page", "database")))
        assertTrue(rows.any { it.styles.contains("mention") })
    }
    @Test fun codeGetsCopyAndTheLongBlockCarriesItsTruncationNote() {
        val code = plan("quote, code, rule, table, image").single { it.kind == "code" }
        assertTrue(code.copy && code.language == "python" && code.scrolls)
        val long = plan("hostile: long code block")
        assertTrue(long.first().kind == "code" && long.first().copy)
        assertEquals("more", long.last().kind)
        assertEquals(RichText.label("more").replace("{count}", "900 characters"), long.last().text)
        assertEquals("…and 900 characters more", long.last().text)
        assertEquals("with a hint", long.last().text + " · Open in GitHub", RichTextPlan.of(doc(case("hostile: long code block")), "Open in GitHub").last().text)
        val tool = RichTextPlan.code("a\nb", "diff", more = 5)
        assertEquals(listOf("code", "more"), tool.map { it.kind }); assertEquals("diff", tool[0].colouring); assertEquals("…and 5 more lines", tool[1].text)
        assertEquals(listOf("code", "diff", "json", "log", "code"), listOf(null, "diff", "json", "log", "kt").map { RichText.codeKind(it) })
        assertEquals("patch is a diff", "diff", RichText.codeKind("patch"))
    }
    @Test fun aLinkThatNamesAnotherDomainShowsTheRealHost() {
        val rows = plan("hostile: bidi and zero-width in link text")
        assertTrue(rows.single().text.contains("(evil.example)"))
        val own = RichTextPlan.of(RichText.parseLight("[example.com](https://www.example.com/a) and [paypal.com](https://evil.example)")).single()
        assertEquals("example.com and paypal.com (evil.example)", own.text)
        assertEquals(listOf("https://www.example.com/a", "https://evil.example"), own.links)
    }
    @Test fun deeplyNestedAndWideTreesPlanWithoutTrouble() {
        assertEquals(9, plan("hostile: depth bomb").size)
        val wide = plan("hostile: wide and long table").single { it.kind == "table" }
        assertTrue(wide.columns <= 12 && wide.rows <= 100)
    }
    @Test fun safeUrlOnlyPassesPlainWebAndMailLinks() {
        for (ok in listOf("https://example.com", "http://example.com/a?b=c#d", "mailto:ada@example.com", "https://xn--bcher-kva.example/x", "HTTPS://Example.com:8443/p", "https://[::1]/x")) assertEquals(ok, RichText.safeUrl(ok))
        assertEquals("padding is trimmed, as on the web", "https://example.com", RichText.safeUrl("  https://example.com  "))
        for (bad in listOf("javascript:alert(1)", "JavaScript:alert(1)", "data:text/html,x", "file:///etc/passwd", "/docs", "docs/a", "//example.com", "example.com", "https://user:pw@example.com", "https://user@example.com",
            "https://exa mple.com", "https://example.com/a b", "https://example.com\u202e/x", "https://exa\u200bmple.com", "https://example.com/\u0001", "https:example.com", "https://", "https:///x", "mailto:nobody", "ftp://example.com", "", "   ", "https://" + "a".repeat(2050)))
            assertNull(bad, RichText.safeUrl(bad))
        assertNull(RichText.safeUrl(null))
    }
    @Test fun linkHostDecodesPunycodeAndMailtoShowsTheAddress() {
        assertEquals("bücher.example", RichText.linkHost("https://xn--bcher-kva.example/"))
        assertEquals("münchen.de", RichText.linkHost("https://xn--mnchen-3ya.de/path"))
        assertEquals("www.example.com", RichText.linkHost("https://WWW.Example.com:8443/a?b#c"))
        assertEquals("ada@example.com", RichText.linkHost("mailto:ada@example.com?subject=x"))
        assertEquals("", RichText.linkHost("/relative"))
        assertNull("a truncated punycode label is left as it is", RichText.punycodeDecode("bcher-k"))
    }
    @Test fun withoutDocsStripsRenderTreesAtEveryDepthAndKeepsTheRest() {
        val value = Json.parseToJsonElement("""{"kind":"x","doc":{"v":1,"blocks":[]},"items":[{"id":"a","doc":{"v":1},"markdown":"m","nested":{"bodyDoc":{"v":1},"keep":1}}],"preview":{"bodyDoc":{"v":1},"body":"b"}}""").jsonObject
        val clean = RichText.withoutDocs(value)
        assertEquals(Json.parseToJsonElement("""{"kind":"x","items":[{"id":"a","markdown":"m","nested":{"keep":1}}],"preview":{"body":"b"}}"""), clean)
        assertFalse(clean.toString().contains("\"doc\"") || clean.toString().contains("bodyDoc"))
    }
    @Test fun lightTextFeedsTheSamePlanTheRendererDraws() {
        val rows = RichTextPlan.light("**Pick up** milk\n\n- [x] eggs\n- [ ] bread\n\n```\nls\n```")
        assertEquals(listOf("paragraph", "item", "paragraph", "item", "paragraph", "code"), rows.map { it.kind })
        assertTrue(rows[0].styles.contains("bold") && rows[0].text == "Pick up milk")
        assertEquals(listOf(true, false), rows.filter { it.kind == "item" }.map { it.checked })
        assertEquals("Pick up milk eggs bread ls", RichText.plainText(RichText.parseLight("**Pick up** milk\n\n- [x] eggs\n- [ ] bread\n\n```\nls\n```")))
    }
    @Test fun noCardSourceUsesAWebViewOrHtmlParsing() {
        val dir = File(System.getProperty("orbit.cardSources"))
        val files = dir.listFiles { file -> file.extension == "kt" }!!.toList()
        assertTrue(files.any { it.name == "RichTextUi.kt" } && files.any { it.name == "NotionCards.kt" })
        for (file in files) {
            val source = file.readText()
            assertFalse(file.name + " must not use a WebView", Regex("\\bWebView\\b").containsMatchIn(source) || source.contains("android.webkit"))
            assertFalse(file.name + " must not parse HTML", source.contains("Html.fromHtml") || source.contains("fromHtml(") || source.contains("HtmlCompat"))
        }
    }
}
