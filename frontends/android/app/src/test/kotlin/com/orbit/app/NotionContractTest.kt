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
                val row = contract.step(queue.removeFirst()); NotionHttpResponse(row.getValue("status").jsonPrimitive.int, row.getValue("response").toString())
            },
            object : NotionSession { override fun valid(owner: String) = valid && owner == "alice"; override suspend fun token(forceRefresh: Boolean) = "firebase-only" },
            CoroutineScope(SupervisorJob() + Dispatchers.Unconfined), { "op-${++ids}" })
    }
    private fun rig() = Rig(this)

    @Test fun theDeclarationFieldsAreExactlyTheSharedModelFields() {
        val shared = Json.parseToJsonElement(File(contractFile.parentFile.parentFile, "config/notion-tool.json").readText()).jsonObject
        assertEquals("the baked config matches shared/config", shared.getValue("modelFields").jsonArray.map { it.jsonPrimitive.content }, NotionModel.modelFields)
        assertEquals(shared.getValue("operations").jsonArray.map { it.jsonPrimitive.content }, NotionModel.operations)
        assertEquals(listOf("operation", "connectionId", "intent", "paramsJson", "toolName", "argumentsJson", "taskId"), NotionModel.modelFields)
        for (forbidden in listOf("approve", "digest", "typedConfirmation", "confirm", "tier", "token")) assertFalse("no $forbidden field for the model", forbidden in NotionModel.modelFields)
        assertEquals(listOf("search", "recent", "page", "comments", "query_database", "create_page", "update_properties", "comment", "trash"), NotionModel.intentNames)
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
        assertEquals("notion_page", text(r.store.tool(obj("""{"operation":"intent","intent":"page","paramsJson":"{\"pageId\":\"x\"}"}""")).get("card"), "kind"))
        r.queue.add("recent rate limited")
        assertEquals("rate_limited", text(r.store.tool(obj("""{"operation":"intent","intent":"recent"}""")), "code"))
        r.queue.add("invalid params")
        val invalid = r.store.tool(obj("""{"operation":"intent","intent":"search","paramsJson":"{\"query\":\"x\",\"secret\":\"y\"}"}"""))
        assertEquals("error", text(invalid, "status")); assertEquals("invalid_params", text(invalid, "code"))
        assertEquals("read results never need the user", false, r.deck.deck.items.filter { it.id.startsWith("notion-card") }.any { it.attention })
    }

    @Test fun writesAreReviewsApprovalIsDigestBoundAndTypedConfirmationIsHighTierOnly() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        r.queue.add("comment review")
        val prepared = r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"pageId\":\"x\",\"text\":\"Copy is final\"}"}"""))
        assertEquals("review_required", text(prepared, "status")); assertTrue(text(prepared, "message")!!.contains("approves it there"))
        assertFalse("the model never sees the digest or the review", prepared.containsKey("action") || prepared.toString().contains("digest"))
        val id = "notion:" + text(prepared, "taskId")
        val review = r.deck.plans.first { it.id == id }
        assertEquals("pending", review.status)
        assertTrue("a pending review needs the user", r.deck.deck.items.first { it.id == id }.attention)
        assertEquals("the assistant can't close a pending review", "needs_user", r.deck.deck.close(id, CloseBy.Model).result)
        assertEquals(1, r.deck.deck.items.count { it.id == id })
        assertTrue(NotionModel.typedMatches(review.notion!!, ""))
        r.queue.add("approve comment"); r.store.approve(review.notion!!).join()
        val approval = r.sent.last()
        assertEquals("/actions/${text(review.notion, "id")}/approve", approval.path)
        assertEquals(text(review.notion, "digest"), text(approval.body, "digest")); assertFalse(approval.body!!.containsKey("typedConfirmation"))

        r.queue.add("trash review")
        val trash = r.store.tool(obj("""{"operation":"intent","intent":"trash","paramsJson":"{\"pageIds\":[\"x\"]}"}"""))
        val row = r.deck.plans.first { it.id == "notion:" + text(trash, "taskId") }.notion!!
        assertEquals("high", text(trash, "tier")); assertEquals("Old spec", text(row, "confirmationText"))
        assertFalse(NotionModel.typedMatches(row, "")); assertFalse("the title must match exactly", NotionModel.typedMatches(row, "old spec")); assertTrue(NotionModel.typedMatches(row, "Old spec"))
        r.queue.add("approve trash"); r.store.approve(row, "Old spec").join()
        assertEquals("Old spec", text(r.sent.last().body, "typedConfirmation")); assertEquals(text(row, "digest"), text(r.sent.last().body, "digest"))
        r.queue.add("trash needs the typed title"); r.store.approve(row, "old spec").join()
        assertTrue("the backend refusal is shown on the card, not retried", r.store.error.isNotBlank() && r.sent.count { it.path.endsWith("/approve") } == 3)
        assertEquals(listOf("pending", "unknown"), CardTool.attentionRules["notion_review"])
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
