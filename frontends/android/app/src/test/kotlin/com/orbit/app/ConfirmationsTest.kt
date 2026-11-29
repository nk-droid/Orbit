package com.orbit.app
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File
/**
 * Spoken and typed confirmations (docs/features/confirmations.md): every kind of review becomes a group member with its own
 * question, each decision sends `via`, and the 10-minute browser grant is never voice-approvable. Group semantics and the
 * phrase vectors are replayed in ToolSchedulerTest; the Notion and GitHub stores are driven end to end in their contract tests.
 */
class ConfirmationsTest {
    private fun obj(text: String) = Json.parseToJsonElement(text).jsonObject
    private fun source(name: String) = File("src/main/kotlin/com/orbit/app/$name").readText()
    private fun text(value: JsonObject, key: String) = (value[key] as? JsonPrimitive)?.contentOrNull

    @Test fun theBakedConfigMatchesSharedConfirmationsJson() {
        val shared = Json.parseToJsonElement(File(System.getProperty("orbit.voiceApproval")).parentFile.parentFile.resolve("config/confirmations.json").readText()).jsonObject
        assertEquals(shared.getValue("message").jsonPrimitive.content, Confirmations.message)
        assertEquals(shared.getValue("sources").jsonObject.keys, setOf("notion", "github", "google", "browser", "tasks", "workflow", "memory", "screen", "settings"))
        for ((key, label) in shared.getValue("sources").jsonObject) assertEquals(label.jsonPrimitive.content, Confirmations.sourceLabel(key))
        assertEquals("Type nk/x in the message box to confirm.", Confirmations.reply("typed_needed", "nk/x"))
        assertEquals("Which one? Tap it on its card, or ask me to bring it up again.", Confirmations.reply("clarify"))
        assertEquals("That review expired. Ask me to prepare it again.", Confirmations.reply("expired"))
        assertNull(Confirmations.reply("yes")); assertNull(Confirmations.reply(null))
        assertEquals("Add a comment. Should I go ahead? Say yes or no.", Confirmations.single("Add a comment."))
        assertEquals("Add a comment. Should I go ahead? Say yes or no.", Confirmations.single("Add a comment"))
    }
    @Test fun theModelIsToldOnceWhatHappenedToAReviewItAskedAboutHere() {
        val shared = Json.parseToJsonElement(File(System.getProperty("orbit.voiceApproval")).parentFile.parentFile.resolve("config/confirmations.json").readText()).jsonObject.getValue("outcomes").jsonObject.mapValues { it.value.jsonPrimitive.content }
        assertEquals(shared, Outcomes.texts); assertEquals(setOf("done", "failed", "no", "expired", "unknown"), shared.keys)
        for (text in shared.values) assertTrue(text, text.startsWith("[Orbit app] ") && "{summary}" in text)
        val notes = mutableListOf<OutcomeNote>(); val outcomes = Outcomes(); val stop = outcomes.subscribe { notes.add(it) }
        outcomes.update("google", "x", "succeeded", "Not asked here."); assertTrue(notes.isEmpty())
        outcomes.track("google", "a"); for (status in listOf("pending", "executing", "sending_scheduled")) outcomes.update("google", "a", status, "Add “Meridian review”."); assertTrue("only a final outcome is told", notes.isEmpty())
        repeat(2) { outcomes.update("google", "a", "succeeded", "Add “Meridian review”.") }
        assertEquals(listOf(OutcomeNote(shared.getValue("done").replace("{summary}", "Add “Meridian review”."), true)), notes)
        outcomes.track("notion", "b"); outcomes.update("notion", "b", "cancelled", "Create a page."); assertFalse("a no is told, not announced", notes[1].speak); assertTrue("said no" in notes[1].text)
        outcomes.track("notion", "c"); outcomes.update("notion", "c", "failed", "Create a page.", "Notion returned an error."); assertTrue(notes[2].speak && "Notion returned an error." in notes[2].text)
        stop(); outcomes.track("notion", "d"); outcomes.update("notion", "d", "succeeded", "x"); assertEquals(3, notes.size)
    }
    /** A yes typed while Orbit is working used to be refused as busy. Connecting is the only time a message is refused. */
    @Test fun aMessageTypedWhileOrbitWorksIsKeptNotRefused() {
        assertTrue("if (canQueue) { sendLater(text); accepted(); return }" in source("VoiceViewModel.kt"))
        val runtime = source("OrbitRuntime.kt"); assertTrue(runtime.indexOf("voice.canQueue && !transitioning") in 1 until runtime.indexOf("failed(Composer.BUSY)"))
        assertTrue("screen.privateMode || voice.connecting) return" in source("MainActivity.kt")); assertFalse("voice.busy" in source("MainActivity.kt"))
        for (file in listOf("NotionStore.kt", "GitHubStore.kt", "WorkspaceStore.kt")) { assertTrue(file, "outcomes?.track(" in source(file)); assertTrue(file, "outcomes?.update(" in source(file)) }
    }
    @Test fun browserActionsDialogsAndScreenshotsJoinTheGroupButTheTenMinuteGrantDoesNot() {
        val action = obj("""{"id":"a1","tool":"type","status":"pending_approval","element":"Search box","text":"remote","origin":"https://remoteok.com","digest":"d","expiresAt":9999999999}""")
        val review = ConfirmationReviews.browserAction(buildJsonObject { put("status", "approval_required"); put("action", action) })!!
        assertEquals("browser", review.member.source); assertEquals("a1", review.member.id); assertTrue(review.member.voice); assertTrue(review.member.tap)
        assertEquals(listOf("https://remoteok.com"), review.member.targets); assertEquals("a1", (review.fields["reviewId"] as JsonPrimitive).content)
        assertTrue((review.fields["approvalPrompt"] as JsonPrimitive).content.endsWith("Say yes or no."))
        assertEquals(Confirmations.message, (review.fields["message"] as JsonPrimitive).content)
        val dialog = ConfirmationReviews.browserAction(buildJsonObject { put("status", "approval_required"); put("action", obj("""{"id":"d1","tool":"dialog","status":"pending_approval","element":"confirm dialog: Leave?"}""")) })!!
        assertTrue("accepting a page dialog is a member", dialog.member.voice)
        val backend = ConfirmationReviews.browserAction(buildJsonObject { put("status", "approval_required"); put("approvalPrompt", "Backend question? Say yes or no."); put("action", action) })!!
        assertEquals("the backend's own prompt wins", "Backend question? Say yes or no.", (backend.fields["approvalPrompt"] as JsonPrimitive).content)
        val shots = ConfirmationReviews.browserScreenshots(buildJsonObject { put("status", "permission_required") }, "s1")!!
        assertEquals("screenshots:s1", shots.member.id); assertEquals("Can Orbit see the Orbit browser for this session? Say yes or no.", (shots.fields["approvalPrompt"] as JsonPrimitive).content)
        assertNull(ConfirmationReviews.browserScreenshots(buildJsonObject { put("status", "permission_required") }, null))
        // Granted, running and grant results are never reviews, and the model has no grant field.
        assertNull(ConfirmationReviews.browserAction(buildJsonObject { put("status", "executing"); put("action", obj("""{"id":"a2","status":"executing"}""")) }))
        assertNull(ConfirmationReviews.browserAction(obj("""{"status":"ok","grants":[{"origin":"https://remoteok.com"}]}""")))
        assertThrows(IllegalArgumentException::class.java) { BrowserSessionModel.requestBody(obj("""{"operation":"click","grant":true}"""), "op") }
        assertFalse("grant" in BrowserSessionModel.modelFields || "origin" in BrowserSessionModel.modelFields)
        assertFalse("the grant request carries no via", source("BrowserSessionStore.kt").lines().first { it.contains("fun grant(") }.contains("via"))
    }
    @Test fun workflowDraftsTaskPlansMemorySuggestionsAndScreenAccessAreMembers() {
        val draft = obj("""{"id":"w1","definition":{"name":"Job search"},"errors":[],"digest":"x"}""")
        val workflow = ConfirmationReviews.workflowDraft(draft)!!
        assertEquals("workflow", workflow.member.source); assertEquals(listOf("Job search"), workflow.member.targets)
        assertEquals("Save this as the workflow “Job search”? Say yes or no.", (workflow.fields["approvalPrompt"] as JsonPrimitive).content)
        assertNull("a draft with problems isn't asked about", ConfirmationReviews.workflowDraft(obj("""{"id":"w2","definition":{"name":"x"},"errors":["Fix me"]}""")))
        val plan = ConfirmationReviews.taskPlan(obj("""{"id":"t1","title":"Trip","status":"awaiting_approval"}"""))!!
        assertEquals("tasks", plan.member.source); assertTrue((plan.fields["approvalPrompt"] as JsonPrimitive).content.contains("Trip"))
        assertNull(ConfirmationReviews.taskPlan(obj("""{"id":"t1","title":"Trip","status":"draft"}""")))
        val memory = ConfirmationReviews.memorySuggestion(obj("""{"id":"m1","text":"you are vegetarian"}"""))!!
        assertEquals("Should I remember that you are vegetarian? Say yes or no.", (memory.fields["approvalPrompt"] as JsonPrimitive).content)
        val screen = ConfirmationReviews.screen("r1", 1.0)
        assertEquals("screen", screen.member.source); assertEquals(1.0, screen.member.expiresAt!!, 0.0)
        assertEquals("Can Orbit look at your screen on this device for this session? Say yes or no.", (screen.fields["approvalPrompt"] as JsonPrimitive).content)
        for (review in listOf(workflow, plan, memory, screen)) { assertTrue(review.member.voice); assertEquals(Confirmations.message, (review.fields["message"] as JsonPrimitive).content); assertEquals(review.member.id, (review.fields["reviewId"] as JsonPrimitive).content) }
        val result = workflow.applyTo(obj("""{"status":"draft"}"""))
        assertEquals("draft", text(result, "status")); assertEquals("w1", text(result, "reviewId"))
    }
    @Test fun googleWritesAreVoiceMembersAndAGmailSendHasItsOwnQuestion() {
        val event = JSONObject("""{"id":"g1","service":"calendar","tool":"calendar.create_event","status":"pending","digest":"d","preview":{"summary":"Create a Calendar event.","title":"Standup"},"expiresAt":9999999999}""")
        val member = googleMember(event)
        assertTrue(member.voice); assertTrue(member.tap); assertFalse(member.ownQuestion); assertEquals("google", member.source)
        assertEquals("Create a Calendar event. Should I go ahead? Say yes or no.", googleApprovalPrompt(event))
        val send = JSONObject("""{"id":"g2","service":"gmail","tool":"gmail.send","status":"pending","digest":"d","preview":{"emailPreview":{"subject":"Lunch","to":["ada@example.com"],"cc":["bob@example.com"]}}}""")
        val sendMember = googleMember(send)
        assertTrue(sendMember.ownQuestion); assertFalse(sendMember.tap)
        assertEquals("Send this email to ada@example.com, bob@example.com? Say yes or no.", googleApprovalPrompt(send))
        val backend = JSONObject("""{"id":"g3","service":"chat","tool":"chat.send","status":"pending","preview":{"summary":"Post this message.","approvalPrompt":"Post it? Say yes or no."}}""")
        assertEquals("Post it? Say yes or no.", googleApprovalPrompt(backend))
        assertTrue(googleConfirmationVoice(JSONObject("""{"confirmation":{"mode":"form","message":"Sure?","requestedSchema":{"properties":{}}}}""")))
        assertFalse("a form that needs values stays on the card", googleConfirmationVoice(JSONObject("""{"confirmation":{"mode":"form","requestedSchema":{"properties":{"name":{"type":"string"}},"required":["name"]}}}""")))
        assertFalse("a link stays on the card", googleConfirmationVoice(JSONObject("""{"confirmation":{"mode":"url","url":"https://accounts.google.com/x"}}""")))
    }
    @Test fun aGmailSendIsDecidedByAYesOnlyWhenItIsAlone() = runBlocking {
        val decided = mutableListOf<String>()
        val recorder = object : MemberActions {
            override suspend fun approve(member: GroupMember, via: String) { decided.add("approve ${member.id} $via") }
            override suspend fun reject(member: GroupMember, via: String) { decided.add("reject ${member.id} $via") }
        }
        val alone = ApprovalGroup(mapOf("google" to recorder, "notion" to recorder))
        alone.add(googleMember(JSONObject("""{"id":"s","service":"gmail","tool":"gmail.send","status":"pending","preview":{"emailPreview":{"to":["a@b.c"]}},"expiresAt":9999999999}""")))
        assertEquals("yes", alone.hear("yes please", "voice")); assertEquals(listOf("approve s voice"), decided)
        decided.clear()
        val grouped = ApprovalGroup(mapOf("google" to recorder, "notion" to recorder))
        grouped.add(GroupMember("notion", "n", "Add a comment.", listOf("A"), voice = true, tap = true))
        grouped.add(googleMember(JSONObject("""{"id":"s","service":"gmail","tool":"gmail.send","status":"pending","preview":{"emailPreview":{"to":["a@b.c"]}},"expiresAt":9999999999}""")))
        assertEquals("yes", grouped.hear("yes", "typed")); assertEquals(listOf("approve n typed"), decided)
        assertTrue(grouped.prompt()!!.endsWith("One needs a tap on its card."))
    }
    @Test fun everyApproveAndRejectSendsHowTheUserAnswered() {
        val expected = mapOf(
            "WorkspaceStore.kt" to listOf("put(\"via\", via)", "put(\"via\", \"card\")"),
            "GitHubStore.kt" to listOf("approveBody(row, member.confirmText, via)", "put(\"via\", via)", "put(\"via\", \"card\")"),
            "NotionStore.kt" to listOf("put(\"via\", via)", "put(\"via\", \"card\")"),
            "BrowserSessionStore.kt" to listOf("put(\"via\", via)", "put(\"via\", \"card\")"),
            "WorkflowStore.kt" to listOf("put(\"via\", via)", "put(\"via\", \"card\")"),
            "MemoryStore.kt" to listOf("put(\"via\", via)"),
            "TaskStore.kt" to listOf("put(\"via\", via)"),
        )
        for ((file, needles) in expected) { val text = source(file); for (needle in needles) assertTrue("$file sends via ($needle)", text.contains(needle)) }
        assertEquals("voice", NotionModel.approveBody(obj("""{"digest":"d"}"""), "voice")["via"]?.jsonPrimitive?.content)
        assertEquals("typed", GitHubModel.approveBody(obj("""{"digest":"d","requiresTypedConfirmation":true,"confirmationText":"a/b"}"""), "a/b", "typed")["via"]?.jsonPrimitive?.content)
        assertEquals("card", GitHubModel.approveBody(obj("""{"digest":"d"}"""), null)["via"]?.jsonPrimitive?.content)
    }
    @Test fun notionAndGitHubResultsCarryTheApprovalPromptAndTheSharedMessage() {
        val notion = NotionModel.modelView(obj("""{"action":{"id":"n1","status":"pending","tier":"low","preview":{"summary":"Add a comment to a Notion page."}}}"""))
        assertEquals("n1", text(notion, "reviewId")); assertEquals("Add a comment to a Notion page. Should I go ahead? Say yes or no.", text(notion, "approvalPrompt")); assertEquals(Confirmations.message, text(notion, "message"))
        val github = GitHubModel.modelView(obj("""{"action":{"id":"h1","status":"pending","tier":"low","preview":{"summary":"Comment on issue #3."}}}"""))
        assertEquals("Comment on issue #3. Should I go ahead? Say yes or no.", text(github, "approvalPrompt")); assertEquals(Confirmations.message, text(github, "message"))
        val typed = GitHubModel.modelView(obj("""{"action":{"id":"h2","status":"pending","tier":"high","requiresTypedConfirmation":true,"confirmationText":"ada/site","preview":{"summary":"Merge."}}}"""))
        assertEquals("Type ada/site in the message box to confirm, or say no to cancel.", text(typed, "approvalPrompt"))
        val member = GitHubModel.member(obj("""{"id":"h2","status":"pending","requiresTypedConfirmation":true,"confirmationText":"ada/site","preview":{"summary":"Merge."}}"""))
        assertEquals("ada/site", member.confirmText); assertFalse(member.tap); assertTrue(member.voice)
    }
    @Test fun groupMessagesAnnotateEveryKindOfReviewAndDropTheSingleQuestion() = runBlocking {
        val none = object : MemberActions { override suspend fun approve(member: GroupMember, via: String) {}; override suspend fun reject(member: GroupMember, via: String) {} }
        val group = ApprovalGroup(mapOf("browser" to none, "memory" to none))
        val browser = ConfirmationReviews.browserAction(buildJsonObject { put("status", "approval_required"); put("action", obj("""{"id":"a1","tool":"click","status":"pending_approval","element":"Search","origin":"https://x.com"}""")) })!!
        val memory = ConfirmationReviews.memorySuggestion(obj("""{"id":"m1","text":"you like tea"}"""))!!
        group.add(browser.member); group.add(memory.member)
        val out = annotateGroup(group, listOf("browse_web" to browser.applyTo(obj("""{"status":"approval_required"}""")), "memory" to memory.applyTo(obj("""{"status":"suggested"}"""))))
        assertNull("a group member loses its single question", out[0]["approvalPrompt"]); assertNull(out[1]["approvalPrompt"])
        assertNull(out[0]["groupPrompt"]); assertTrue(out[1]["groupPrompt"]!!.jsonPrimitive.content.startsWith("2 changes are ready"))
    }
    @Test fun cardsThatTakeAYesNowSayAYesWorks() {
        for (file in listOf("PendingChangesCard.kt", "BrowserSessionCard.kt", "TaskPlanCard.kt", "WorkflowCards.kt", "MemoryUi.kt", "GoogleCards.kt")) assertTrue("$file", source(file).contains("Confirmations.CARD_HINT"))
        assertEquals("Say yes or no, or use the buttons.", Confirmations.CARD_HINT)
    }
    @Test fun cardCommandsRunOnlyWhenExactlyOneVisibleCardOffersThem() {
        CardCommands.clear()
        val ran = mutableListOf<String>()
        assertFalse("no card offers it", CardCommands.run("summarize", "typed"))
        val off1 = CardCommands.register("summarize") { ran.add("one $it") }
        assertTrue(CardCommands.run("summarize", "voice")); assertEquals(listOf("one voice"), ran)
        val off2 = CardCommands.register("summarize") { ran.add("two $it") }
        assertFalse("two cards offer it, so nothing runs", CardCommands.run("summarize", "voice")); assertEquals(1, ran.size)
        off2(); off1(); assertEquals(0, CardCommands.count("summarize"))
        CardCommands.clear()
    }
}
