package com.orbit.app
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
/** Replays shared/fixtures/notion-contract.json (recorded from the real backend routes) through NotionStore and the card rules. Mirrors frontends/web/scripts/check-notion.mjs. */
class NotionContractTest {
    private val contractFile = File(System.getProperty("orbit.notionContract"))
    private val steps = Json.parseToJsonElement(contractFile.readText()).jsonObject.getValue("steps").jsonArray.map { it.jsonObject }
    private fun step(name: String) = steps.first { it.getValue("name").jsonPrimitive.content == name }
    private fun obj(json: String) = Json.parseToJsonElement(json).jsonObject
    private fun text(value: JsonElement?, key: String) = NotionModel.text(value, key)
    private val labels = NotionModel.labels

    data class Sent(val method: String, val path: String, val body: JsonObject?)
    /** The deck rules a real TaskCardStore applies, without the Android Handler: plans come from NotionModel, attention from card-tool.json. */
    private class Deck : NotionCards {
        val deck = CardDeck(); val plans = mutableListOf<NotionCardPlan>(); private var count = 0
        override fun recordNotion(result: JsonObject, explicit: Boolean) {
            val plan = NotionModel.cardPlan(result, explicit) ?: return
            val id = plan.id ?: "notion-card:${++count}"
            plans.removeAll { it.id == plan.id && plan.id != null }; plans.add(plan.copy(id = id))
            deck.add(DeckCard(id, CardRules.needsAttention(CardTool.attentionRules, plan.kind, plan.status, false), true), explicit)
        }
    }
    private class Rig(val contract: NotionContractTest) {
        val sent = mutableListOf<Sent>(); val queue = ArrayDeque<String>(); var valid = true; val deck = Deck(); var ids = 0
        val store = NotionStore("alice", deck,
            { method, path, token, body ->
                assertEquals("firebase-only", token)
                sent.add(Sent(method, path, body?.let { Json.parseToJsonElement(it).jsonObject }))
                val row = contract.step(queue.removeFirst()); NotionHttpResponse(row.getValue("status").jsonPrimitive.int, contract.future(row.getValue("response")).toString())
            },
            object : NotionSession { override fun valid(owner: String) = valid && owner == "alice"; override suspend fun token(forceRefresh: Boolean) = "firebase-only" },
            CoroutineScope(SupervisorJob() + Dispatchers.Unconfined), { "op-${++ids}" })
    }
    /** The recording normalises expiresAt to the past; pending reviews get a live expiry, as check-notion.mjs does. */
    private fun future(value: JsonElement): JsonElement {
        if (value !is JsonObject) return value
        fun fix(action: JsonElement): JsonElement = if (action is JsonObject && text(action, "status") == "pending") JsonObject(action + ("expiresAt" to JsonPrimitive(System.currentTimeMillis() / 1000.0 + 600))) else action
        return JsonObject(value.mapValues { (key, item) -> when { key == "action" -> fix(item); key == "actions" && item is JsonArray -> JsonArray(item.map { fix(it) }); else -> item } })
    }
    private fun rig() = Rig(this)
    private val vectors = Json.parseToJsonElement(File(System.getProperty("orbit.voiceApproval")).readText()).jsonObject.getValue("vectors").jsonArray.map { it.jsonObject }
    @Test fun theSharedVoiceApprovalVectorsDecideTheSameOnEveryClient() {
        assertTrue(vectors.size >= 20)
        for (vector in vectors) assertEquals(vector.toString(), (vector.getValue("expect") as? JsonPrimitive)?.contentOrNull, VoiceApproval.decide(vector.getValue("text").jsonPrimitive.content))
        assertNull(VoiceApproval.decide(null))
    }
    @Test fun userAnswerHandsOverOnlyTheUsersOwnWordsAtABoundary() = runBlocking {
        val heard = mutableListOf<Pair<String, String>>()
        val answer = UserAnswer { text, via -> heard.add(text to via); if (text == "yes") "yes" else null }
        answer.speech("yes "); answer.speech("go ahead"); assertTrue("nothing before a boundary", heard.isEmpty())
        answer.boundary(); assertEquals(listOf("yes go ahead" to "voice"), heard)
        answer.boundary(); assertEquals("a boundary with nothing heard hands over nothing", 1, heard.size)
        answer.speech("never mind"); answer.reset(); answer.boundary(); assertEquals("reset drops what was heard", 1, heard.size)
        answer.speech("stale words"); assertEquals("a typed answer says what it decided", "yes", answer.typed("yes")); answer.boundary()
        assertEquals("typed text is heard as typed and replaces earlier speech", listOf("yes go ahead" to "voice", "yes" to "typed"), heard)
        val failing = UserAnswer { _, _ -> error("boom") }; failing.speech("yes"); failing.boundary(); assertNull(failing.typed("yes"))
    }

    @Test fun theDeclarationFieldsAreExactlyTheSharedModelFields() {
        val shared = Json.parseToJsonElement(File(contractFile.parentFile.parentFile, "config/notion-tool.json").readText()).jsonObject
        assertEquals("the baked config matches shared/config", shared.getValue("modelFields").jsonArray.map { it.jsonPrimitive.content }, NotionModel.modelFields)
        assertEquals(shared.getValue("operations").jsonArray.map { it.jsonPrimitive.content }, NotionModel.operations)
        assertEquals(listOf("operation", "connectionId", "intent", "paramsJson", "toolName", "argumentsJson", "taskId"), NotionModel.modelFields)
        for (forbidden in listOf("approve", "digest", "typedConfirmation", "confirm", "tier", "token")) assertFalse("no $forbidden field for the model", forbidden in NotionModel.modelFields)
        assertEquals(listOf("search", "recent", "all_pages", "page", "pages", "comments", "query_database", "create_page", "update_properties", "comment", "trash"), NotionModel.intentNames)
        assertTrue(NotionModel.name == "notion" && NotionModel.instruction.isNotBlank())
    }

    @Test fun unknownFieldsOperationsAndIntentsAreRefusedBeforeAnyRequest() = runBlocking {
        val r = rig()
        for (bad in listOf("""{"operation":"approve"}""", """{"operation":"intent","intent":"search","digest":"x"}""", """{"operation":"intent","intent":"approve_all"}""", """{"operation":"call","toolName":"notion-delete-pages","typedConfirmation":"x"}""")) {
            assertEquals(bad, "error", text(r.store.tool(obj(bad)), "status"))
        }
        assertTrue("nothing was sent", r.sent.isEmpty())
        assertThrows(IllegalArgumentException::class.java) { NotionModel.checkModelArgs(obj("""{"operation":"call","argumentsJson":"[1]"}""")) }
        assertThrows(IllegalArgumentException::class.java) { NotionModel.checkModelArgs(obj("""{"operation":"call","argumentsJson":"not json"}""")) }
        assertEquals(JsonObject(emptyMap()), NotionModel.checkModelArgs(obj("""{"operation":"status"}""")).params)
    }

    @Test fun statusShowsTheAccountsCardAndPendingReviewsFromOtherDevices() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions"))
        r.store.refresh(true)
        assertEquals("Acme", text(r.store.connections[0], "workspaceName"))
        assertEquals(listOf("/status", "/actions"), r.sent.map { it.path })
        assertTrue(r.deck.plans.any { it.kind == "notion_accounts" })
        assertTrue(r.deck.plans.any { it.kind == "notion_review" && it.status == "pending" })
        assertEquals("the only connected workspace is selected", "id-1", r.store.selected)
        for (key in listOf("connect", "disconnect", "check", "readOnly", "saveLabel", "reconnect")) assertTrue("label $key", NotionModel.label(key).isNotBlank() && NotionModel.label(key) != key)
    }

    @Test fun readsBecomeListAndPageCardsAndErrorsKeepTheirCode() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        r.queue.add("search")
        val searched = r.store.tool(obj("""{"operation":"intent","intent":"search","paramsJson":"{\"query\":\"plan\"}"}"""))
        assertEquals("notion_list", text(searched["card"], "kind"))
        val list = r.deck.plans.first { it.kind == "notion_list" }
        assertEquals("Launch plan", text(NotionModel.list(list.data, "items")[0], "title")); assertEquals("Notion search", list.title)
        val body = r.sent.last().body!!
        assertEquals("the selected workspace is sent explicitly", r.store.selected, text(body, "connectionId"))
        assertEquals("op-1", text(body, "operationId")); assertEquals("plan", text(body["params"], "query"))
        r.queue.add("page")
        val pageResult = r.store.tool(obj("""{"operation":"intent","intent":"page","paramsJson":"{\"pageId\":\"x\"}"}"""))
        assertEquals("notion_page", text(pageResult.get("card"), "kind"))
        // rich text (spec: rich-text): the page arrives with a render tree and the card plans it as a document, not raw markdown
        val pageDoc = RichText.docOf((pageResult["card"] as JsonObject)["doc"])
        assertNotNull("a page arrives with a render tree", pageDoc)
        assertTrue("the page plans as a document", RichTextPlan.of(pageDoc!!).isNotEmpty() && RichTextPlan.of(pageDoc).none { it.kind == "code" && it.text.startsWith("{") })
        r.queue.add("recent rate limited")
        assertEquals("rate_limited", text(r.store.tool(obj("""{"operation":"intent","intent":"recent"}""")), "code"))
        r.queue.add("invalid params")
        val invalid = r.store.tool(obj("""{"operation":"intent","intent":"search","paramsJson":"{\"query\":\"x\",\"secret\":\"y\"}"}"""))
        assertEquals("error", text(invalid, "status")); assertEquals("invalid_params", text(invalid, "code"))
        assertEquals("read results never need the user", false, r.deck.deck.items.filter { it.id.startsWith("notion-card") }.any { it.attention })
    }

    @Test fun writesAreReviewsAndOnlyTheUsersOwnYesOrNoDecidesThem() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        r.queue.add("comment review")
        val prepared = r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"pageId\":\"x\",\"text\":\"Copy is final\"}"}"""))
        assertEquals("review_required", text(prepared, "status")); assertTrue(text(prepared, "message")!!.contains("Ask the user the approvalPrompt"))
        assertTrue(text(prepared, "approvalPrompt")!!.endsWith("Say yes or no."))
        assertFalse("the model never sees the digest or the review", prepared.containsKey("action") || prepared.toString().contains("digest"))
        val id = "notion:" + text(prepared, "taskId")
        val review = r.deck.plans.first { it.id == id }
        assertNotNull("a review preview carries its body as a render tree", RichText.docOf(NotionModel.obj(review.notion, "preview")?.get("bodyDoc")))
        assertEquals("pending", review.status)
        assertTrue("a pending review needs the user", r.deck.deck.items.first { it.id == id }.attention)
        assertEquals("the assistant can't close a pending review", "needs_user", r.deck.deck.close(id, CloseBy.Model).result)
        assertEquals(1, r.deck.deck.items.count { it.id == id })
        for (key in listOf("voiceHint")) assertTrue(NotionModel.label(key).isNotBlank() && NotionModel.label(key) != key)
        for (via in listOf("card", "voice", "typed")) assertTrue(NotionModel.label("approvedVia", via)!!.isNotBlank())
        assertNull("the typed prompt label is gone", NotionModel.labels["typedPrompt"])
        assertFalse("no typed confirmation on the action", review.notion!!.containsKey("requiresTypedConfirmation") || review.notion.containsKey("confirmationText"))
        var before = r.sent.size
        assertNull(r.store.hearUser("what does it change?", "voice")); assertEquals("a question decides nothing", before, r.sent.size)
        assertNull(r.store.hearUser("yes but put it under projects instead please", "voice")); assertEquals("a long answer decides nothing", before, r.sent.size)
        r.queue.add("approve comment")
        assertEquals("yes", r.store.hearUser("Yes, go ahead.", "typed"))
        val approval = r.sent.last()
        assertEquals("/actions/${text(review.notion, "id")}/approve", approval.path)
        assertEquals(text(review.notion, "digest"), text(approval.body, "digest")); assertEquals("typed", text(approval.body, "via")); assertFalse(approval.body!!.containsKey("typedConfirmation"))
        before = r.sent.size
        assertNull("an answer decides the asked review only once", r.store.hearUser("yes", "voice")); assertEquals(before, r.sent.size)
        r.queue.add("trash review")
        val trash = r.store.tool(obj("""{"operation":"intent","intent":"trash","paramsJson":"{\"pageIds\":[\"x\"]}"}"""))
        val row = r.deck.plans.first { it.id == "notion:" + text(trash, "taskId") }.notion!!
        assertEquals("high", text(trash, "tier")); assertTrue(text(trash, "approvalPrompt")!!.contains("“Old spec”"))
        r.queue.add("approve trash by voice")
        assertEquals("yes", r.store.hearUser("yeah", "voice"))
        assertEquals("voice", text(r.sent.last().body, "via")); assertFalse(r.sent.last().body!!.containsKey("typedConfirmation")); assertEquals(text(row, "digest"), text(r.sent.last().body, "digest"))
        r.queue.add("stale review")
        val stale = r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"pageId\":\"x\",\"text\":\"Later\"}"}"""))
        r.queue.add("comment done")
        assertEquals("no", r.store.hearUser("no, don't", "voice"))
        assertTrue("a no rejects the review", r.sent.last().path == "/actions/${text(stale, "taskId")}/cancel")
        r.queue.add("page changed after review")
        assertNull("nothing is asked now, so a yes decides nothing", r.store.hearUser("yes", "voice"))
        val card = r.deck.plans.first { it.id == "notion:" + text(stale, "taskId") }.notion!!
        r.queue.add("page changed after review"); r.store.approve(card).join()
        assertEquals("card", text(r.sent.last().body, "via")); assertTrue("the backend refusal is shown on the card, not retried", r.store.error.isNotBlank())
        assertEquals(listOf("pending", "unknown"), CardTool.attentionRules["notion_review"])
    }
    @Test fun severalPagesAreOneCardAndSeveralChangesAreDecidedByOneYes() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        // all_pages: "all my pages" browses every section with no query; every item has an ID and its section
        r.queue.add("all pages")
        val everything = r.store.tool(obj("""{"operation":"intent","intent":"all_pages"}"""))
        assertEquals("all_pages", text(r.sent.last().body, "intent"))
        assertTrue(NotionModel.list(everything["card"], "items").let { items -> items.size >= 2 && items.all { text(it, "id") != null && text(it, "section") != null } })
        assertEquals(NotionModel.label("allPagesTitle"), r.deck.plans.first { it.kind == "notion_list" && text(it.data, "intent") == "all_pages" }.title)
        // pages: one call reads several pages; the failed one carries its code and message
        r.queue.add("pages in parallel")
        val pages = r.store.tool(obj("""{"operation":"intent","intent":"pages","paramsJson":"{\"pageIds\":[\"a\",\"b\",\"c\"]}"}"""))
        assertEquals("notion_pages", text(pages["card"], "kind"))
        assertEquals(listOf("succeeded", "succeeded", "failed"), NotionModel.list(pages["card"], "items").map { text(it, "status") })
        assertEquals("the intent's params reach the backend as sent", listOf("a", "b", "c"), NotionModel.list(r.sent.last().body!!["params"], "pageIds").map { (it as JsonPrimitive).content })
        val pagesCard = r.deck.plans.first { it.kind == "notion_pages" }
        NotionModel.list(pagesCard.data, "items").filter { text(it, "status") == "succeeded" }.forEach { item -> assertNotNull("each read page carries a render tree", RichText.docOf((item as JsonObject)["doc"])) }
        assertEquals("${labels.getValue("pagesTitle").jsonPrimitive.content} (3)", pagesCard.title)
        assertEquals("no_access", text(NotionModel.list(pagesCard.data, "items")[2], "code"))
        assertTrue(NotionModel.label("pageFailed").isNotBlank() && NotionModel.label("pageFailed") != "pageFailed" && NotionModel.label("pagesTitle") != "pagesTitle")
        assertEquals("a read never needs the user", false, r.deck.deck.items.first { it.id == pagesCard.id }.attention)
        r.queue.add("pages over the limit")
        assertEquals("invalid_params", text(r.store.tool(obj("""{"operation":"intent","intent":"pages","paramsJson":"{\"pageIds\":[\"p0\"]}"}""")), "code"))
        // group: three reviews in one turn, one spoken yes
        assertNull(r.store.hearUser("show me the comments", "voice"))  // the user's next turn seals the older group
        val grouped = mutableListOf<JsonObject>()
        for (name in listOf("group review 1", "group review 2", "group review 3")) { r.queue.add(name); grouped.add(r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"pageId\":\"x\",\"text\":\"Shipped\"}"}"""))) }
        assertTrue(grouped.all { text(it, "status") == "review_required" })
        assertEquals(3, r.store.group.size())
        assertTrue(r.store.group.prompt()!!.matches(Regex("^3 changes are ready: .*“Launch plan”.*“Old spec”.*“Roadmap”\\. Should I go ahead with all 3\\? Say yes or no\\.$")))
        val attention = CardRules.needsAttention(CardTool.attentionRules, "pending_changes", "pending", false)
        assertTrue("the Pending changes card needs the user", attention)
        val deck = CardDeck(); deck.add(DeckCard("group:1", attention, true), true)
        assertEquals("the assistant can't close it", "needs_user", deck.close("group:1", CloseBy.Model).result)
        for (name in listOf("group approve 1", "group approve 2", "group approve 3")) r.queue.add(name)
        val before = r.sent.size
        assertEquals("yes", r.store.hearUser("yes", "voice"))
        val approvals = r.sent.drop(before)
        assertEquals("one yes approves all three", grouped.map { "/actions/${text(it, "taskId")}/approve" }.sorted(), approvals.map { it.path }.sorted())
        assertTrue("each with via=voice", approvals.all { text(it.body, "via") == "voice" })
        val digests = approvals.map { text(it.body, "digest")!! }
        assertEquals("each with its own digest", 3, digests.toSet().size); assertTrue(digests.all { Regex("^[0-9a-z-]+$").matches(it) })
        assertTrue(r.store.group.view.entries.none { it.state == "pending" })
        assertEquals(listOf("approved", "approved", "approved"), r.store.group.view.entries.map { it.state })
        // the next spoken yes finds nothing left to decide
        val after = r.sent.size; assertNull(r.store.hearUser("yes", "voice")); assertEquals(after, r.sent.size)
    }
    @Test fun refusalsAreSurfacedWithTheirCodeAndNeverRetried() = runBlocking {
        val r = rig()
        for ((name, args, code) in listOf(
            Triple("blocked tool", """{"operation":"call","toolName":"notion-create-file-upload","argumentsJson":"{}"}""", "unsupported_in_orbit"),
            Triple("backend-only field", """{"operation":"call","toolName":"notion-delete-pages","argumentsJson":"{\"page_ids\":[\"x\"],\"user_confirmed\":true}"}""", "backend_only_argument"),
            Triple("read-only refuses changes", """{"operation":"intent","intent":"comment","paramsJson":"{\"pageId\":\"x\",\"text\":\"x\"}"}""", "read_only_connection"),
            Triple("two workspaces need a choice", """{"operation":"intent","intent":"recent"}""", "account_selection_required"))) {
            r.queue.add(name); val before = r.sent.size
            val result = r.store.tool(obj(args))
            assertEquals(name, code, text(result, "code")); assertEquals(name, "error", text(result, "status")); assertEquals("$name isn't retried", before + 1, r.sent.size)
        }
    }

    @Test fun connectOpensOnlyNotionAuthorizationLinks() = runBlocking {
        val r = rig(); r.queue.add("connect"); r.store.connect(label = "Work").join()
        assertEquals("/connect", r.sent.last().path); assertEquals("Work", text(r.sent.last().body, "label"))
        // The recorded link points at a .test issuer, which Orbit must refuse to open.
        assertEquals("", r.store.authorizationUrl); assertTrue(r.store.error.contains("unsupported authorization link"))
        assertNotNull(NotionModel.safeAuthorizationURL("https://mcp.notion.com/authorize?x=1")); assertNull(NotionModel.safeAuthorizationURL("https://mcp.notion.test/authorize"))
        assertNull(NotionModel.safeAuthorizationURL("http://mcp.notion.com/authorize")); assertNull(NotionModel.safeAuthorizationURL("https://a:b@mcp.notion.com/authorize"))
    }

    @Test fun onlyHttpsNotionLinksOpen() {
        assertEquals("https://www.notion.so/abc", NotionModel.safeNotionURL("https://www.notion.so/abc"))
        assertEquals("https://www.notion.so/x", NotionModel.safeNotionURL("https://www.notion.so/x"))
        for (bad in listOf("http://www.notion.so/a", "https://notion.so.evil.test/a", "https://a:b@www.notion.so/", "javascript:alert(1)", "https://www.notion.site/x", "https://www.notion.so:8443/x", "https://www.notion.so\\@evil.test/", "")) assertNull(bad, NotionModel.safeNotionURL(bad))
        assertNull(NotionModel.safeNotionURL(null)); assertNull(NotionModel.safeNotionURL("https://www.notion.so/" + "a".repeat(2000)))
    }

    @Test fun anAccountSwitchDropsLateResponses() = runBlocking {
        val r = rig(); r.queue.add("status connected"); r.valid = false
        val late = r.store.tool(obj("""{"operation":"status"}"""))
        assertEquals("error", text(late, "status")); assertTrue(text(late, "error")!!.contains("account changed")); assertTrue("no request after the switch", r.sent.isEmpty())
    }

}
