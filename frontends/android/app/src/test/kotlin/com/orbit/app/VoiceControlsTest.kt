package com.orbit.app
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.*
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Test
import java.io.File

/**
 * Buttons and settings by voice or typing (docs/features/confirmations.md): the shared vectors and confirm flows of
 * shared/fixtures/voice-controls.json, the registry (ambiguity, exclusion, withdrawal), and the `orbit_settings` tool
 * (list, prepare, approve, reject, unknown fields) against a fake settings host.
 */
class VoiceControlsTest {
    private val fixtureFile = File(System.getProperty("orbit.voiceControls"))
    private val fixture = Json.parseToJsonElement(fixtureFile.readText()).jsonObject
    private fun text(value: JsonElement?) = (value as? JsonPrimitive)?.contentOrNull
    private val fixtureControls = fixture.getValue("controls").jsonArray.map { row ->
        val value = row.jsonObject
        VoiceControl(text(value["id"])!!, text(value["label"])!!, text(value["kind"]) ?: "button", (value["aliases"] as? JsonArray).orEmpty().map { it.jsonPrimitive.content })
    }
    @After fun cleanUp() { VoiceControlRegistry.clear(); VoiceControlRegistry.settings = { emptyList() } }

    @Test fun theBakedSettingsConfigMatchesTheSharedFile() {
        val shared = Json.parseToJsonElement(fixtureFile.parentFile.parentFile.resolve("config/settings.json").readText()).jsonObject
        assertEquals(shared, SettingsModel.config)
        assertEquals(listOf("list", "open", "prepare"), SettingsModel.operations)
        assertEquals(listOf("operation", "setting", "value", "panel"), SettingsModel.modelFields)
        assertEquals(shared.getValue("panels").jsonArray.map { it.jsonPrimitive.content }, SettingsModel.panels)
    }

    @Test fun everySharedVectorMatchesAsExpected() {
        for (vector in fixture.getValue("vectors").jsonArray.map { it.jsonObject }) {
            val said = text(vector["text"])!!; val expect = vector["expect"]
            val found = matchControl(said, fixtureControls)
            when {
                expect == null || expect is JsonNull -> assertNull("“$said” decides nothing", found)
                text(expect.jsonObject["outcome"]) == "ambiguous" -> { assertTrue("“$said” is ambiguous", found is ControlMatch.Ambiguous); assertEquals(text(expect.jsonObject["label"]), (found as ControlMatch.Ambiguous).label) }
                else -> {
                    assertTrue("“$said” matches", found is ControlMatch.Hit); found as ControlMatch.Hit
                    assertEquals("“$said” control", text(expect.jsonObject["control"]), found.control.id)
                    assertEquals("“$said” action", text(expect.jsonObject["action"]), found.action)
                    assertEquals("“$said” value", text(expect.jsonObject["value"]), found.value)
                }
            }
        }
    }

    @Test fun everySharedConfirmFlowRunsOnlyOnTheUsersNextYes() {
        for (flow in fixture.getValue("confirmFlow").jsonArray.map { it.jsonObject }) {
            val ran = mutableListOf<String>()
            val controls = fixtureControls.map { c -> VoiceControl(c.id, c.label, c.kind, c.aliases) { ran.add(c.id); null } }
            val router = VoiceControlRouter({ controls }) { control, value -> control.run(value) }
            val steps = flow.getValue("steps").jsonArray.map { it.jsonPrimitive.content }
            val notices = steps.map { router.hear(it)?.notice }
            assertEquals("steps $steps", flow.getValue("ran").jsonArray.map { it.jsonPrimitive.content }, ran)
            assertEquals("Delete all memories? This can't be undone. Say yes or no.", notices[0])
            assertNull("nothing stays pending after the answer", router.pending)
            if (steps[1] == "no") assertEquals("Cancelled: Delete all memories.", notices[1])
        }
    }

    @Test fun aRunControlShowsTheDoneReplyAndAToggleGetsItsValue() {
        val values = mutableListOf<Boolean?>()
        val controls = fixtureControls.map { c -> VoiceControl(c.id, c.label, c.kind, c.aliases, checked = { false }) { v -> values.add(v); null } }
        val router = VoiceControlRouter({ controls }) { control, value -> control.run(value) }
        assertEquals("Snooze 10 min.", router.hear("tap snooze 10 min")!!.notice)
        assertEquals("Learn from conversations.", router.hear("turn off learn from conversations")!!.notice)
        assertEquals(listOf<Boolean?>(null, false), values)
        assertEquals("More than one control is called “Done”. Say which card, or tap it.", router.hear("done")!!.notice)
        assertNull(router.hear("what's the weather in tokyo"))
    }

    @Test fun theRegistryCountsOnlyShownControlsAndWithdrawsThemWhenTheyLeave() {
        val off1 = VoiceControlRegistry.register(VoiceControl("a", "Done")); val off2 = VoiceControlRegistry.register(VoiceControl("b", "Done"))
        assertTrue(VoiceControlRegistry.match("done") is ControlMatch.Ambiguous)
        off2()
        assertEquals("a", (VoiceControlRegistry.match("press done") as ControlMatch.Hit).control.id)
        off1()
        assertNull(VoiceControlRegistry.match("done"))
    }

    @Test fun excludedLabelsAreNeverMatchedAndTheTenMinuteGrantIsNotNameable() {
        for (label in listOf("Approve", "Reject", "Send", "Post", "Create draft", "Approve all", "Save workflow", "Let Orbit see this browser", "Allow clicks on this site for 10 min", "Accept", "Continue with Google")) {
            val off = VoiceControlRegistry.register(VoiceControl("x", label))
            assertNull(label, VoiceControlRegistry.match(label)); assertNull("press $label", VoiceControlRegistry.match("press $label"))
            off()
        }
        assertTrue(VoiceControlRules.shared.isExcluded("Allow clicks on this site for 10 min"))
        assertTrue(VoiceControlRules.shared.isConfirm("Cancel reminder")); assertTrue(VoiceControlRules.shared.isConfirm("Sign out"))
    }

    @Test fun aVisibleControlStandsInForASettingWithTheSameName() {
        VoiceControlRegistry.settings = { listOf(VoiceControl("setting:setup_again", "Set up Orbit again"), VoiceControl("setting:sign_out", "Sign out", destructive = true)) }
        val off = VoiceControlRegistry.register(VoiceControl("visible", "Set up Orbit again…"))
        assertEquals("visible", (VoiceControlRegistry.match("set up orbit again") as ControlMatch.Hit).control.id)
        off()
        assertEquals("setting:setup_again", (VoiceControlRegistry.match("set up orbit again") as ControlMatch.Hit).control.id)
        assertEquals("confirm", (VoiceControlRegistry.match("sign out") as ControlMatch.Hit).action)
    }

    // ----- orbit_settings ------------------------------------------------------------------------------------------

    private class FakeHost : SettingsHost {
        val values = mutableMapOf("memory_enabled" to true, "memory_learn" to true, "hybrid_cloud_fallback" to true, "voice_interruptions" to false, "background_conversation" to false, "hey_orbit" to false)
        val applied = mutableListOf<Pair<String, Boolean?>>(); val opened = mutableListOf<String>()
        var unavailable = setOf<String>()
        var outcome: (String) -> SettingOutcome = { SettingOutcome.applied }
        override fun value(id: String) = values[id]
        override fun available(id: String) = id !in unavailable
        override suspend fun apply(id: String, value: Boolean?): SettingOutcome { applied.add(id to value); if (value != null && outcome(id).status == "applied") values[id] = value; return outcome(id) }
        override fun open(panel: String): Boolean { opened.add(panel); return true }
    }
    private class Setup(val host: FakeHost = FakeHost()) {
        val notices = mutableListOf<String>()
        val tool: SettingsTool = SettingsTool({ host }, { group }, CoroutineScope(SupervisorJob() + Dispatchers.Unconfined), Dispatchers.Unconfined) { notices.add(it) }
        val group: ApprovalGroup = ApprovalGroup(mapOf("settings" to tool.groupActions))
    }
    private fun call(setup: Setup, vararg pairs: Pair<String, Any>) = setup.tool.tool(JSONObject().also { json -> pairs.forEach { json.put(it.first, it.second) } })

    @Test fun listShowsThisDevicesSettingsWithValuesAndAvailability() {
        val setup = Setup(); setup.host.unavailable = setOf("connect_notion")
        val rows = call(setup, "operation" to "list").getJSONArray("settings")
        val byId = (0 until rows.length()).associate { rows.getJSONObject(it).getString("id") to rows.getJSONObject(it) }
        assertEquals(SettingsModel.here.map { it.id }, byId.keys.toList())
        assertFalse("macOS-only Chrome profile access isn't listed", "chrome_profile_access" in byId)
        assertEquals("on", byId.getValue("memory_enabled").getString("value")); assertEquals("off", byId.getValue("voice_interruptions").getString("value"))
        assertTrue(byId.getValue("notifications").isNull("value")); assertEquals("os", byId.getValue("notifications").getString("needs"))
        assertTrue(byId.getValue("delete_all_memories").getBoolean("destructive")); assertFalse(byId.getValue("connect_notion").getBoolean("available"))
        assertEquals(setOf("id", "label", "type", "value", "available", "needs", "destructive"), byId.getValue("hey_orbit").keys().asSequence().toSet())
    }

    @Test fun prepareReturnsAReviewAndOnlyTheUsersYesAppliesIt() = runBlocking {
        val setup = Setup()
        val review = call(setup, "operation" to "prepare", "setting" to "memory_learn", "value" to "off")
        assertEquals("review_required", review.getString("status")); assertEquals("Turn off Learn from conversations? Say yes or no.", review.getString("approvalPrompt"))
        assertEquals(Confirmations.message, review.getString("message")); assertTrue(review.getString("reviewId").startsWith("settings-"))
        assertTrue("prepare changes nothing", setup.host.applied.isEmpty())
        val member = setup.group.members().single(); assertEquals("settings", member.source); assertTrue(member.voice); assertTrue(member.tap)
        assertNull("words that aren't a yes or no decide nothing", setup.group.hear("tell me a joke", "voice"))
        assertEquals("yes", setup.group.hear("yes", "voice"))
        assertEquals(listOf<Pair<String, Boolean?>>("memory_learn" to false), setup.host.applied)
        assertEquals("Done: Learn from conversations is off.", setup.notices.last())
        assertTrue(setup.group.members().isEmpty())
    }

    @Test fun aNoRejectsAndAppliesNothing() = runBlocking {
        val setup = Setup()
        call(setup, "operation" to "prepare", "setting" to "voice_interruptions", "value" to "on")
        assertEquals("no", setup.group.hear("no thanks", "voice"))
        assertTrue(setup.host.applied.isEmpty()); assertEquals("Cancelled: Allow voice interruptions.", setup.notices.last())
    }

    @Test fun actionsAndDestructiveSettingsUseTheirOwnQuestions() = runBlocking {
        val setup = Setup()
        assertEquals("Set up Orbit again? Say yes or no.", call(setup, "operation" to "prepare", "setting" to "setup_again").getString("approvalPrompt"))
        val destructive = call(setup, "operation" to "prepare", "setting" to "delete_all_memories")
        assertEquals("Delete all memories? This can't be undone. Say yes or no.", destructive.getString("approvalPrompt")); assertTrue(destructive.getBoolean("destructive"))
        assertEquals(2, setup.group.size())
        setup.group.approveAll()
        assertEquals(listOf<Pair<String, Boolean?>>("setup_again" to null, "delete_all_memories" to null), setup.host.applied)
    }

    @Test fun needsATapIsReportedInsteadOfApplied() = runBlocking {
        val setup = Setup(); setup.host.outcome = { id -> if (id == "hey_orbit") SettingOutcome.requiresTap("Android asks for microphone and notification access.") else SettingOutcome.applied }
        call(setup, "operation" to "prepare", "setting" to "hey_orbit", "value" to "on")
        assertEquals("yes", setup.group.hear("yes please", "voice"))
        assertEquals("Hey Orbit needs a tap on this device: Android asks for microphone and notification access.", setup.notices.last())
    }

    @Test fun unavailableUnchangedAndUnmetRequirementsAreReportedWithoutAReview() {
        val setup = Setup(); setup.host.unavailable = setOf("connect_github")
        assertEquals("unavailable", call(setup, "operation" to "prepare", "setting" to "connect_github").getString("status"))
        val macOnly = call(setup, "operation" to "prepare", "setting" to "chrome_profile_access")
        assertEquals("unavailable", macOnly.getString("status")); assertEquals("Allow Chrome profile access isn't available on this device.", macOnly.getString("message"))
        assertEquals("unchanged", call(setup, "operation" to "prepare", "setting" to "memory_enabled", "value" to "on").getString("status"))
        setup.host.values["memory_enabled"] = false
        assertEquals("unavailable", call(setup, "operation" to "prepare", "setting" to "memory_learn", "value" to "off").getString("status"))
        assertEquals(0, setup.group.size())
    }

    @Test fun unknownOperationsFieldsSettingsAndValuesAreRefusedBeforeAnythingRuns() {
        val setup = Setup()
        fun refused(vararg pairs: Pair<String, Any>) { val result = call(setup, *pairs); assertEquals(result.toString(), "error", result.getString("status")) }
        refused("operation" to "approve", "setting" to "memory_enabled"); refused("operation" to "prepare", "setting" to "memory_learn", "value" to "off", "confirm" to true)
        refused("operation" to "list", "setting" to "memory_learn"); refused("operation" to "open", "panel" to "memory", "value" to "on"); refused("operation" to "prepare", "setting" to "nope", "value" to "on")
        refused("operation" to "prepare", "setting" to "memory_learn"); refused("operation" to "prepare", "setting" to "memory_learn", "value" to "maybe"); refused("operation" to "prepare", "setting" to "sign_out", "value" to "on")
        refused("operation" to "prepare", "setting" to "x".repeat(65)); refused("operation" to "open", "panel" to "admin")
        assertTrue(setup.host.applied.isEmpty()); assertEquals(0, setup.group.size())
    }

    @Test fun openShowsEveryPanelAndChangesNothing() {
        val setup = Setup()
        for (panel in SettingsModel.panels) assertEquals(panel, "opened", call(setup, "operation" to "open", "panel" to panel).getString("status"))
        assertEquals(SettingsModel.panels, setup.host.opened); assertTrue(setup.host.applied.isEmpty())
    }

    @Test fun namedSettingsRunThroughTheSameApplyFunctionAsTheScreen() = runBlocking {
        val setup = Setup()
        VoiceControlRegistry.settings = { setup.tool.controls() }
        val router = VoiceControlRouter { control, value -> control.run(value) }
        assertNull("a setting posts its own notice", router.hear("turn off learn from conversations")?.notice)
        assertEquals(listOf<Pair<String, Boolean?>>("memory_learn" to false), setup.host.applied)
        assertEquals("Done: Learn from conversations is off.", setup.notices.last())
        assertEquals("Delete all memories? This can't be undone. Say yes or no.", router.hear("delete all memories")!!.notice)
        assertEquals(1, setup.host.applied.size)
        assertTrue(router.hear("yes")!!.consumed)
        assertEquals("delete_all_memories" to null, setup.host.applied.last())
        assertNull("a macOS-only setting is not registered on Android", VoiceControlRegistry.match("allow chrome profile access"))
        router.hear("enable allow voice interruptions")
        assertEquals("Done: Allow voice interruptions is on.", setup.notices.last())
    }
}
