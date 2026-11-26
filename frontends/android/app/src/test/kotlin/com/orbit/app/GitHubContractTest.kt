package com.orbit.app
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
/** Replays shared/fixtures/github-contract.json (recorded from the real backend routes) through GitHubStore and the card rules. Mirrors frontends/web/scripts/check-github.mjs. */
class GitHubContractTest {
    private val contractFile = File(System.getProperty("orbit.githubContract"))
    private val steps = Json.parseToJsonElement(contractFile.readText()).jsonObject.getValue("steps").jsonArray.map { it.jsonObject }
    private fun step(name: String) = steps.first { it.getValue("name").jsonPrimitive.content == name }
    private fun obj(json: String) = Json.parseToJsonElement(json).jsonObject
    private fun text(value: JsonElement?, key: String) = GitHubModel.text(value, key)
    private val labels = GitHubModel.labels

    data class Sent(val method: String, val path: String, val body: JsonObject?)
    /** The deck rules a real TaskCardStore applies, without the Android Handler: plans come from GitHubModel, attention from card-tool.json. */
    private class Deck : GitHubCards {
        val deck = CardDeck(); val plans = mutableListOf<GitHubCardPlan>(); private var count = 0
        override fun recordGitHub(result: JsonObject, explicit: Boolean) {
            val plan = GitHubModel.cardPlan(result, explicit) ?: return
            val id = plan.id ?: "github-card:${++count}"
            plans.removeAll { it.id == plan.id && plan.id != null }; plans.add(plan.copy(id = id))
            deck.add(DeckCard(id, CardRules.needsAttention(CardTool.attentionRules, plan.kind, plan.status, false), true), explicit)
        }
    }
    private class Rig(val contract: GitHubContractTest) {
        val sent = mutableListOf<Sent>(); val queue = ArrayDeque<String>(); var valid = true; val deck = Deck(); var ids = 0
        val store = GitHubStore("alice", deck,
            { method, path, token, body ->
                assertEquals("firebase-only", token)
                sent.add(Sent(method, path, body?.let { Json.parseToJsonElement(it).jsonObject }))
                val row = contract.step(queue.removeFirst()); GitHubHttpResponse(row.getValue("status").jsonPrimitive.int, contract.future(row.getValue("response")).toString())
            },
            object : GitHubSession { override fun valid(owner: String) = valid && owner == "alice"; override suspend fun token(forceRefresh: Boolean) = "firebase-only" },
            CoroutineScope(SupervisorJob() + Dispatchers.Unconfined), { "op-${++ids}" })
    }
    /** The recording normalises expiresAt to the past; pending reviews get a live expiry so a spoken answer can decide them. */
    private fun future(value: JsonElement): JsonElement {
        if (value !is JsonObject) return value
        fun fix(action: JsonElement): JsonElement = if (action is JsonObject && (action["status"] as? JsonPrimitive)?.content == "pending") JsonObject(action + ("expiresAt" to JsonPrimitive(System.currentTimeMillis() / 1000.0 + 600))) else action
        return JsonObject(value.mapValues { (key, item) -> when { key == "action" -> fix(item); key == "actions" && item is JsonArray -> JsonArray(item.map { fix(it) }); else -> item } })
    }
    private fun rig() = Rig(this)

    @Test fun theDeclarationFieldsAreExactlyTheSharedModelFields() {
        val shared = Json.parseToJsonElement(File(contractFile.parentFile.parentFile, "config/github-tool.json").readText()).jsonObject
        assertEquals("the baked config matches shared/config", shared.getValue("modelFields").jsonArray.map { it.jsonPrimitive.content }, GitHubModel.modelFields)
        assertEquals(shared.getValue("operations").jsonArray.map { it.jsonPrimitive.content }, GitHubModel.operations)
        assertEquals(listOf("operation", "connectionId", "intent", "paramsJson", "toolName", "argumentsJson", "taskId"), GitHubModel.modelFields)
        for (forbidden in listOf("approve", "digest", "typedConfirmation", "confirm", "tier", "token")) assertFalse("no $forbidden field for the model", forbidden in GitHubModel.modelFields)
        val intents = Json.parseToJsonElement(File(contractFile.parentFile.parentFile, "config/github-intents.json").readText()).jsonObject.getValue("intents").jsonObject.keys.toList()
        assertEquals(intents, GitHubModel.intentNames); assertEquals(15, GitHubModel.intentNames.size)
        assertTrue(GitHubModel.name == "github" && GitHubModel.instruction.isNotBlank())
    }
    @Test fun twoChangesFromOneTurnAreApprovedByOneSpokenYesWithVia() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        val group = ApprovalGroup(mapOf("github" to r.store.groupActions)); r.store.group = group
        for (name in listOf("parallel issue read 3", "parallel issue read 5")) {
            r.queue.add(name)
            val read = r.store.tool(obj("""{"operation":"intent","intent":"issue","paramsJson":"{\"repo\":\"ada/site\",\"number\":3}"}"""))
            assertEquals("succeeded", text(read["action"], "status"))
        }
        assertEquals("reads never join a group", 0, group.size())
        val reviews = mutableListOf<JsonObject>()
        for (name in listOf("group review 1", "group review 2")) { r.queue.add(name); reviews.add(r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"repo\":\"ada/site\",\"number\":3,\"body\":\"Shipped\"}"}"""))) }
        assertTrue(reviews.all { text(it, "status") == "review_required" })
        assertEquals(2, group.size()); assertTrue(group.prompt()!!.endsWith("Should I go ahead with both? Say yes or no."))
        assertTrue("each review carries its approvalPrompt and the shared message", reviews.all { text(it, "approvalPrompt")!!.endsWith("Say yes or no.") && text(it, "message") == Confirmations.message && text(it, "reviewId") == text(it, "taskId") })
        var before = r.sent.size
        assertNull("a question decides nothing", group.hear("what does it change?", "voice")); assertEquals(before, r.sent.size)
        r.queue.addAll(listOf("group approve 1", "group approve 2")); before = r.sent.size
        assertEquals("yes", group.hear("yes", "voice"))
        val approvals = r.sent.drop(before)
        assertEquals(reviews.map { "/actions/${text(it, "taskId")}/approve" }.sorted(), approvals.map { it.path }.sorted())
        assertTrue("digest and via only, no typed confirmation", approvals.all { it.body!!.keys == setOf("digest", "via") && text(it.body, "via") == "voice" })
        assertEquals(listOf("approved", "approved"), group.view.entries.map { it.state })
    }
    @Test fun aHighTierChangeNeedsTheRepositoryNameTypedInTheMessageBox() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        val group = ApprovalGroup(mapOf("github" to r.store.groupActions)); r.store.group = group
        r.queue.add("merge review")
        val prepared = r.store.tool(obj("""{"operation":"intent","intent":"merge_pr","paramsJson":"{\"repo\":\"ada/site\",\"number\":4,\"method\":\"squash\"}"}"""))
        assertEquals("Type ada/site in the message box to confirm, or say no to cancel.", text(prepared, "approvalPrompt"))
        val member = group.members().single()
        assertFalse("merges need the typed owner/name, not Approve all", member.tap); assertTrue(member.voice); assertEquals("ada/site", member.confirmText)
        var before = r.sent.size; group.approveAll(); assertEquals("Approve all skips it", before, r.sent.size)
        assertEquals("pending", group.view.entries.single().state)
        assertThrows(IllegalStateException::class.java) { runBlocking { r.store.groupActions.approve(member, "voice") } }
        assertEquals("a spoken yes asks for the name", "typed_needed", group.hear("yes", "voice")); assertEquals(before, r.sent.size)
        assertEquals("the spoken name doesn't count", "typed_needed", group.hear("ada/site", "voice")); assertEquals(before, r.sent.size)
        r.queue.add("approve merge")
        assertEquals("yes", group.hear(" ADA/site ", "typed"))
        assertEquals("typed", text(r.sent.last().body, "via")); assertEquals("ada/site", text(r.sent.last().body, "typedConfirmation"))
        assertEquals("approved", group.view.entries.single().state)
    }
    @Test fun unknownFieldsOperationsAndIntentsAreRefusedBeforeAnyRequest() = runBlocking {
        val r = rig()
        for (bad in listOf("""{"operation":"approve"}""", """{"operation":"intent","intent":"comment","typedConfirmation":"ada/site"}""", """{"operation":"intent","intent":"merge_everything"}""", """{"operation":"call","toolName":"merge_pull_request","digest":"x"}""")) {
            assertEquals(bad, "error", text(r.store.tool(obj(bad)), "status"))
        }
        assertTrue("nothing was sent", r.sent.isEmpty())
        assertThrows(IllegalArgumentException::class.java) { GitHubModel.checkModelArgs(obj("""{"operation":"call","argumentsJson":"[1]"}""")) }
        assertThrows(IllegalArgumentException::class.java) { GitHubModel.checkModelArgs(obj("""{"operation":"call","argumentsJson":"not json"}""")) }
        assertEquals(JsonObject(emptyMap()), GitHubModel.checkModelArgs(obj("""{"operation":"status"}""")).params)
    }
    @Test fun accountsListInstallationsAndShowPendingReviewsFromOtherDevices() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions"))
        r.store.refresh(true)
        assertEquals("opening the card asks for installations", listOf("/status?installations=true", "/actions"), r.sent.map { it.path })
        assertEquals("ada", text(r.store.connections[0], "login"))
        assertEquals("ada", text(GitHubModel.list(r.store.connections[0], "installations")[0], "account"))
        assertTrue(r.deck.plans.any { it.kind == "github_accounts" })
        assertTrue(r.deck.plans.any { it.kind == "github_review" && it.status == "pending" })
        assertEquals("the only connected account is selected", "id-1", r.store.selected)
        for (key in listOf("connect", "disconnect", "readOnly", "saveLabel", "reconnect", "installations", "installMore")) assertTrue("label $key", GitHubModel.label(key).isNotBlank() && GitHubModel.label(key) != key)
        // the recorded install link is on a test host, so the accounts card doesn't offer it
        assertNull(GitHubModel.safeGitHubURL(text(r.store.status, "installUrl")))
        r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh(false); assertEquals("only the card asks for installations", "/status", r.sent[2].path)
    }
    @Test fun readsBecomeListItemAndCodeCards() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        r.queue.add("inbox")
        val inbox = r.store.tool(obj("""{"operation":"intent","intent":"inbox"}"""))
        assertEquals("github_list", text(inbox["card"], "kind"))
        val list = r.deck.plans.first { it.kind == "github_list" }
        assertEquals("GitHub · needs your attention", list.title)
        for (title in listOf("Fix login", "Speed up build")) assertTrue(title, GitHubModel.list(list.data, "items").any { text(it, "title") == title })
        val body = r.sent.last().body!!
        assertEquals("the selected account is sent explicitly", r.store.selected, text(body, "connectionId")); assertEquals("op-1", text(body, "operationId"))
        assertTrue(GitHubModel.list(list.data, "items").any { GitHubModel.safeGitHubURL(text(it, "url")) != null })
        r.queue.add("pr with checks")
        val pr = r.store.tool(obj("""{"operation":"intent","intent":"pr","paramsJson":"{\"repo\":\"ada/site\",\"number\":4}"}"""))
        assertEquals("github_item", text(pr["card"], "kind")); assertEquals("pr", text(pr["card"], "itemKind"))
        val checks = GitHubModel.obj(pr["card"], "checks")!!
        assertEquals(listOf("1", "1", "0"), listOf("passing", "failing", "pending").map { text(checks, it) })
        assertEquals("ada/site #4", r.deck.plans.first { it.kind == "github_item" }.title)
        r.queue.add("file")
        val file = r.store.tool(obj("""{"operation":"intent","intent":"file","paramsJson":"{\"repo\":\"ada/site\",\"path\":\"README.md\"}"}"""))
        assertEquals("github_code", text(file["card"], "kind")); assertTrue(text(file["card"], "text")!!.contains("Old line"))
        assertEquals("README.md", r.deck.plans.first { it.kind == "github_code" }.title)
        // rich text (spec: rich-text): a markdown file arrives as a render tree and plans as a document; other files stay code
        assertEquals("markdown", text(file["card"], "language"))
        val fileDoc = RichText.docOf((file["card"] as JsonObject)["doc"])
        assertNotNull("a markdown file arrives with a render tree", fileDoc)
        assertTrue("the file plans as a document", RichTextPlan.of(fileDoc!!).any { it.kind == "paragraph" } && RichTextPlan.of(fileDoc).none { it.kind == "code" })
        r.queue.add("invalid params")
        val invalid = r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"repo\":\"not a repo\",\"number\":1,\"body\":\"x\"}"}"""))
        assertEquals("error", text(invalid, "status")); assertEquals("invalid_params", text(invalid, "code"))
        assertFalse("read results never need the user", r.deck.deck.items.filter { it.id.startsWith("github-card") }.any { it.attention })
    }
    @Test fun writesAreReviewsApprovalIsDigestBoundAndMergeNeedsTheTypedRepository() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        r.queue.add("comment review")
        val prepared = r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"repo\":\"ada/site\",\"number\":3,\"body\":\"Fixed in #4\"}"}"""))
        assertEquals("review_required", text(prepared, "status")); assertEquals(Confirmations.message, text(prepared, "message")); assertTrue(text(prepared, "approvalPrompt")!!.endsWith("Say yes or no."))
        assertFalse("the model never sees the digest or the review", prepared.containsKey("action") || prepared.toString().contains("digest"))
        val id = "github:" + text(prepared, "taskId")
        val review = r.deck.plans.first { it.id == id }
        assertNotNull("a review preview carries its body as a render tree", RichText.docOf(GitHubModel.obj(review.github, "preview")?.get("bodyDoc")))
        assertEquals("pending", review.status)
        assertTrue("a pending review needs the user", r.deck.deck.items.first { it.id == id }.attention)
        assertEquals("the assistant can't close a pending review", "needs_user", r.deck.deck.close(id, CloseBy.Model).result)
        assertEquals(1, r.deck.deck.items.count { it.id == id })
        assertEquals("ada", text(review.github, "account")); assertEquals("ada/site", text(GitHubModel.obj(review.github, "preview"), "repo"))
        assertTrue(GitHubModel.typedMatches(review.github!!, ""))
        r.queue.add("approve comment"); r.store.approve(review.github!!).join()
        val approval = r.sent.last()
        assertEquals("/actions/${text(review.github, "id")}/approve", approval.path)
        assertEquals(text(review.github, "digest"), text(approval.body, "digest")); assertFalse("typedConfirmation is high tier only", approval.body!!.containsKey("typedConfirmation")); assertEquals("card", text(approval.body, "via"))
        // G6: merging with a failing check is high tier and needs the exact owner/name
        r.queue.add("merge review")
        val merge = r.store.tool(obj("""{"operation":"intent","intent":"merge_pr","paramsJson":"{\"repo\":\"ada/site\",\"number\":4,\"method\":\"squash\"}"}"""))
        val row = r.deck.plans.first { it.id == "github:" + text(merge, "taskId") }.github!!
        assertEquals("high", text(merge, "tier")); assertEquals("ada/site", text(row, "confirmationText"))
        val pull = GitHubModel.obj(GitHubModel.obj(row, "preview"), "pull")!!
        assertEquals("1", text(GitHubModel.obj(pull, "checks"), "failing")); assertEquals("feature", text(pull, "headRef")); assertEquals("sha-4", text(pull, "headSha"))
        assertTrue(GitHubModel.list(GitHubModel.obj(row, "preview"), "warnings").any { (it as JsonPrimitive).content.contains("Checks aren’t all passing") })
        assertFalse(GitHubModel.typedMatches(row, "")); assertFalse("the repository name must be exact", GitHubModel.typedMatches(row, "site")); assertFalse(GitHubModel.typedMatches(row, "ada/Site")); assertTrue(GitHubModel.typedMatches(row, "ada/site"))
        r.queue.add("approve merge"); r.store.approve(row, "ada/site").join()
        assertEquals("ada/site", text(r.sent.last().body, "typedConfirmation")); assertEquals(text(row, "digest"), text(r.sent.last().body, "digest"))
        r.queue.add("merge needs the typed repo"); r.store.approve(row, "site").join()
        assertTrue("the backend refusal is shown on the card, not retried", r.store.error.isNotBlank() && r.sent.count { it.path.endsWith("/approve") } == 3)
        assertEquals(listOf("pending", "unknown"), CardTool.attentionRules["github_review"])
    }
    @Test fun pushToTheDefaultBranchShowsADiffAndAPublicWriteAfterAPrivateReadIsGuarded() = runBlocking {
        val r = rig(); r.queue.addAll(listOf("status connected", "pending actions")); r.store.refresh()
        r.queue.add("push to default branch")
        val push = r.store.tool(obj("""{"operation":"call","toolName":"push_files","argumentsJson":"{\"owner\":\"ada\",\"repo\":\"site\",\"branch\":\"main\",\"message\":\"docs\",\"files\":[{\"path\":\"README.md\",\"content\":\"x\"}]}"}"""))
        val pushRow = r.deck.plans.first { it.id == "github:" + text(push, "taskId") }.github!!
        assertEquals("high", text(pushRow, "tier")); assertTrue(text(GitHubModel.obj(pushRow, "preview"), "diff")!!.contains("-Old line"))
        r.queue.add("public write after private read")
        val guarded = r.store.tool(obj("""{"operation":"intent","intent":"comment","paramsJson":"{\"repo\":\"ada/site\",\"number\":3,\"body\":\"hello\"}"}"""))
        val guardRow = r.deck.plans.first { it.id == "github:" + text(guarded, "taskId") }.github!!
        assertEquals("high", text(guardRow, "tier"))
        assertTrue(GitHubModel.list(GitHubModel.obj(guardRow, "preview"), "warnings").any { (it as JsonPrimitive).content.contains("private repository content") })
        assertEquals("the title says confirm", "GitHub change · confirm", r.deck.plans.first { it.id == "github:" + text(guarded, "taskId") }.title)
    }
    @Test fun checkGitHubReconcilesAnUnknownOutcome() = runBlocking {
        val r = rig()
        val issueRow = step("create issue unknown").getValue("response").jsonObject.getValue("action").jsonObject
        assertEquals("unknown", text(issueRow, "status"))
        r.queue.add("check github reconciles"); r.store.check(issueRow).join()
        assertEquals("/actions/${text(issueRow, "id")}/check", r.sent.last().path)
        assertEquals("succeeded", r.deck.plans.first { it.id == "github:" + text(issueRow, "id") }.status)
        assertTrue("an unknown review needs the user until it is checked", CardRules.needsAttention(CardTool.attentionRules, "github_review", "unknown", false))
        assertFalse(CardRules.needsAttention(CardTool.attentionRules, "github_review", "succeeded", false))
        assertTrue(GitHubModel.label("checkGithub").isNotBlank() && GitHubModel.label("checkGithub") != "checkGithub")
    }
    @Test fun refusalsAreSurfacedWithTheirCodeAndNeverRetried() = runBlocking {
        val r = rig()
        for ((name, args, code) in listOf(
            Triple("blocked tool", """{"operation":"call","toolName":"delete_repository","argumentsJson":"{\"owner\":\"ada\",\"repo\":\"site\"}"}""", "unsupported_in_orbit"),
            Triple("read-only refuses changes", """{"operation":"intent","intent":"comment","paramsJson":"{\"repo\":\"ada/site\",\"number\":3,\"body\":\"x\"}"}""", "read_only_connection"),
            Triple("two accounts need a choice", """{"operation":"intent","intent":"inbox"}""", "account_selection_required"))) {
            r.queue.add(name); val before = r.sent.size
            val result = r.store.tool(obj(args))
            assertEquals(name, code, text(result, "code")); assertEquals(name, "error", text(result, "status")); assertEquals("$name isn't retried", before + 1, r.sent.size)
        }
    }
    @Test fun connectOpensOnlyGitHubAuthorizationLinks() = runBlocking {
        val r = rig(); r.queue.add("connect"); r.store.connect(label = "Work").join()
        assertEquals("/connect", r.sent.last().path); assertEquals("Work", text(r.sent.last().body, "label"))
        // The recorded link points at a .test host, which Orbit must refuse to open.
        assertEquals("", r.store.authorizationUrl); assertTrue(r.store.error.contains("unsupported authorization link"))
        assertNotNull(GitHubModel.safeAuthorizationURL("https://github.com/login/oauth/authorize?client_id=x"))
        for (bad in listOf("https://github.com/evil", "https://github.test/login/oauth/authorize", "http://github.com/login/oauth/authorize", "https://a:b@github.com/login/oauth/authorize", "https://github.com:8443/login/oauth/authorize", "https://gist.github.com/login/oauth/authorize")) assertNull(bad, GitHubModel.safeAuthorizationURL(bad))
        assertNull(GitHubModel.safeAuthorizationURL(null))
    }
    @Test fun onlyHttpsGitHubDotComLinksOpen() {
        assertEquals("https://github.com/ada/site/pull/4", GitHubModel.safeGitHubURL("https://github.com/ada/site/pull/4"))
        for (bad in listOf("http://github.com/a", "https://github.com.evil.example/a", "https://a:b@github.com/", "javascript:alert(1)", "https://gist.github.com/x", "https://github.com:8443/x", "https://github.com\\@evil.test/", "https://github.test/apps/orbit-test/installations/new", "")) assertNull(bad, GitHubModel.safeGitHubURL(bad))
        assertNull(GitHubModel.safeGitHubURL(null)); assertNull(GitHubModel.safeGitHubURL("https://github.com/" + "a".repeat(2000)))
    }
    @Test fun anAccountSwitchDropsLateResponses() = runBlocking {
        val r = rig(); r.queue.add("status connected"); r.valid = false
        val late = r.store.tool(obj("""{"operation":"status"}"""))
        assertEquals("error", text(late, "status")); assertTrue(text(late, "error")!!.contains("account changed")); assertTrue("no request after the switch", r.sent.isEmpty())
    }
    @Test fun pollingKeepsTheLastInstallations() {
        val old = Json.parseToJsonElement("""{"connections":[{"id":"c1","installations":[{"account":"ada"}]},{"id":"c2"}]}""").jsonObject
        val fresh = Json.parseToJsonElement("""{"configured":true,"connections":[{"id":"c1"},{"id":"c2"},{"id":"c3"}]}""").jsonObject
        val merged = GitHubModel.carryInstallations(old, fresh)
        val rows = GitHubModel.list(merged, "connections").map { it as JsonObject }
        assertEquals("ada", GitHubModel.text((rows[0]["installations"] as JsonArray)[0], "account"))
        assertNull(rows[1]["installations"]); assertNull(rows[2]["installations"])
        assertEquals(true, merged["configured"]?.jsonPrimitive?.boolean)
    }
}
