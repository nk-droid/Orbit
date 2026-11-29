package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
/** Replays shared/fixtures/google-contract.json (real backend responses for Maps, mail and chat) through the rules the app uses. */
class GoogleContractTest {
    private val steps = Json.parseToJsonElement(File(System.getProperty("orbit.googleContract")).readText()).jsonObject.getValue("steps").jsonArray.map { it.jsonObject }
    private fun step(name: String) = steps.first { it.getValue("name").jsonPrimitive.content == name }
    private fun response(name: String) = step(name).getValue("response").jsonObject
    private fun action(name: String) = response(name).getValue("action").jsonObject
    private fun code(name: String) = ((response(name)["detail"] as? JsonObject)?.get("code") as? JsonPrimitive)?.content
    private fun obj(json: String) = Json.parseToJsonElement(json).jsonObject

    @Test fun conditionGroupsAndSourceTitlesFollowMapsConfig() {
        assertEquals("clear", GoogleModel.conditionGroup("CLEAR")); assertEquals("partly", GoogleModel.conditionGroup("PARTLY_CLOUDY")); assertEquals("cloudy", GoogleModel.conditionGroup("CLOUDY"))
        assertNull(GoogleModel.conditionGroup("NOT_A_CONDITION")); assertNull(GoogleModel.conditionGroup(null))
        assertEquals("Pizza Place", GoogleModel.shortSourceTitle("Pizza Place - Google Maps")); assertEquals("Weather", GoogleModel.shortSourceTitle("Weather - Google"))
        assertEquals("Google Maps", GoogleModel.shortSourceTitle("Google Maps")); assertEquals(" - Google", GoogleModel.shortSourceTitle(" - Google")); assertEquals("Plain", GoogleModel.shortSourceTitle("Plain"))
    }
    @Test fun mapsGlyphsFallBackToSafeDefaults() {
        assertEquals("thermometer", mapsFactGlyph("temperature")); assertEquals("info", mapsFactGlyph("unknown")); assertEquals("info", mapsFactGlyph(null))
        assertEquals("rain", mapsConditionGlyph("rain")); assertEquals("partly", mapsConditionGlyph(null))
        assertEquals("walk", mapsModeGlyph("walk")); assertEquals("car", mapsModeGlyph("DRIVE"))
    }
    @Test fun mapsCardsKeepSummarySourcesAndOnlyGoogleMapsLinks() {
        val card = response("maps places").getValue("card").jsonObject
        val places = card.getValue("places").jsonArray.map { it.jsonObject }
        assertTrue(places.isNotEmpty() && places.all { GoogleModel.text(it, "name")?.isNotBlank() == true })
        for (link in places.flatMap { listOf("placeUrl", "directionsUrl", "reviewsUrl").mapNotNull { key -> GoogleModel.text(it, key) } }) assertEquals(link, GoogleModel.mapsUrl(link))
        assertEquals("Google Maps", GoogleModel.text(card.getValue("sources").jsonArray[0].jsonObject, "title"))
        val route = response("maps route").getValue("card").jsonObject
        assertEquals("31 min", GoogleModel.text(route, "duration")); assertEquals("18.4 km", GoogleModel.text(route, "distance")); assertNotNull(GoogleModel.mapsUrl(GoogleModel.text(route, "openUrl")))
        val weather = response("maps weather").getValue("card").jsonObject
        assertEquals("weather", GoogleModel.text(weather, "kind"))
        // Readable facts from the live lookup_weather shape: words for labels, units on values.
        assertTrue(weather.getValue("facts").jsonArray.any { GoogleModel.text(it.jsonObject, "label") == "Temperature" && GoogleModel.text(it.jsonObject, "value") == "21.9 °C" })
        assertEquals("needs_area", code("maps places need an area")); assertEquals("not_configured", code("maps not configured"))
        assertEquals(422, step("maps invalid").getValue("status").jsonPrimitive.int)
    }
    @Test fun theAssistantIsToldNamesAndFactsAndTheDisclosureOnlyOnce() {
        val card = response("maps places").getValue("card").jsonObject; val summary = GoogleModel.text(response("maps places"), "summary")
        val first = GoogleModel.mapsModelView(card, summary, true); val later = GoogleModel.mapsModelView(card, summary, false)
        assertEquals(JsonPrimitive(true), first["discloseOnce"]); assertEquals(GoogleModel.spokenDisclosure, GoogleModel.text(first, "say")); assertEquals(JsonPrimitive(false), later["discloseOnce"]); assertNull(later["say"])
        assertFalse("links are not given to the assistant", first.toString().contains("https://"))
        assertEquals(JsonPrimitive(true), first["sourcesOnCard"]); assertEquals(JsonPrimitive(true), first["untrustedData"])
    }
    @Test fun onlyHttpsGoogleMapsLinksOpen() {
        for (ok in listOf("https://www.google.com/maps/place/?q=place_id:X", "https://maps.app.goo.gl/abc", "https://maps.google.com/?q=1", "https://google.com/maps")) assertEquals(ok, GoogleModel.mapsUrl(ok))
        for (bad in listOf("http://www.google.com/maps", "https://www.google.com/search?q=maps", "https://www.google.com.evil.example/maps", "https://evil.example/maps", "javascript:alert(1)", "https://user@www.google.com/maps", "https://www.google.com:8443/maps", "", "not a url")) assertNull(bad, GoogleModel.mapsUrl(bad))
        assertNull(GoogleModel.mapsUrl(null)); assertNull(GoogleModel.mailUrl("https://evil.example/mail")); assertNotNull(GoogleModel.mailUrl("https://mail.google.com/mail/#all/abc"))
    }
    @Test fun locationIsNeverMorePreciseThanTwoDecimals() {
        val random = java.util.Random(7)
        repeat(2000) { val lat = random.nextDouble() * 180 - 90; val rounded = GoogleModel.roundCoarse(lat)
            assertTrue(Math.abs(rounded - lat) <= 0.005 + 1e-9); assertEquals(rounded, Math.round(rounded * 100.0) / 100.0, 0.0) }
        assertEquals(12.97, GoogleModel.roundCoarse(12.971599), 0.0); assertEquals(77.59, GoogleModel.roundCoarse(77.594566), 0.0)
    }
    @Test fun toolArgumentsAreCheckedBeforeAnythingIsSent() {
        GoogleModel.checkMapsArgs(obj("""{"operation":"places","query":"cafe","nearMe":true}"""))
        for (bad in listOf("""{"operation":"places","apiKey":"k"}""", """{"operation":"delete"}""", """{"operation":"places","location":"1,2"}""")) assertThrows(bad, IllegalArgumentException::class.java) { GoogleModel.checkMapsArgs(obj(bad)) }
        GoogleModel.checkWorkspaceArgs(obj("""{"operation":"intent","intent":"mail.check","paramsJson":"{}"}"""))
        for (bad in listOf("""{"operation":"approve","taskId":"x"}""", """{"operation":"send"}""", """{"operation":"intent","intent":"mail.delete"}""", """{"operation":"intent","intent":"mail.send","digest":"f"}""", """{"operation":"intent","intent":"mail.check","paramsJson":"[]"}""", """{"operation":"intent","intent":"mail.check","paramsJson":"nope"}"""))
            assertThrows(bad, IllegalArgumentException::class.java) { GoogleModel.checkWorkspaceArgs(obj(bad)) }
        assertTrue(GoogleModel.intentNames.containsAll(listOf("mail.check", "mail.search", "mail.read", "mail.resolve_recipient", "mail.draft", "mail.send", "chat.spaces", "chat.read", "chat.search", "chat.send")))
    }
    @Test fun theEmailReviewShowsEveryAddressFlagsAndTheRightButtons() {
        val review = action("mail send review"); val email = review.getValue("preview").jsonObject.getValue("emailPreview").jsonObject
        assertEquals("alex.kim@example.test, new.person@example.test", GoogleModel.text(email, "to")); assertEquals("me@example.invalid", GoogleModel.text(email, "from")); assertEquals("See you Friday.", GoogleModel.text(email, "body"))
        assertEquals(listOf("new.person@example.test"), GoogleModel.firstTime(review))
        val pending = GoogleModel.emailReview(review, 0.0); assertTrue(pending.canSend && pending.canCancel && !pending.canUndo)
        val scheduled = GoogleModel.emailReview(JsonObject(review + mapOf("status" to JsonPrimitive("sending_scheduled"), "result" to buildJsonObject { put("undoUntil", 104.0) })), 100.0)
        assertTrue(!scheduled.canSend && scheduled.canUndo); assertEquals(4, scheduled.undoLeft)
        assertFalse(GoogleModel.emailReview(JsonObject(review + mapOf("status" to JsonPrimitive("sending_scheduled"), "result" to buildJsonObject { put("undoUntil", 104.0) })), 105.0).canUndo)
        assertEquals("Draft created in Gmail.", GoogleModel.emailReview(JsonObject(action("mail send done") + mapOf("tool" to JsonPrimitive("create_draft"), "result" to buildJsonObject { put("draftId", "d1") })), 0.0).message)
        val done = GoogleModel.emailReview(action("mail send done"), 0.0); assertEquals("Sent.", done.message); assertNotNull(done.openUrl)
        val unknown = GoogleModel.emailReview(JsonObject(action("mail send two approved") + mapOf("status" to JsonPrimitive("unknown"), "result" to buildJsonObject { put("message", "The connection dropped.") })), 0.0)
        assertTrue(unknown.canCheck && !unknown.canSend && unknown.message.contains("will not be sent again automatically"))
        assertEquals("Cancelled. Nothing was sent.", GoogleModel.emailReview(action("mail send undone"), 0.0).message)
        assertEquals("succeeded", GoogleModel.text(action("mail send checked"), "status")); assertEquals(JsonPrimitive(true), action("mail send checked").getValue("result").jsonObject["reconciled"])
        assertEquals("invalid_email", code("mail invalid email")); assertEquals("account_selection_required", code("mail account choice")); assertEquals("unsupported", GoogleModel.text(response("mail unsupported"), "status"))
    }
    @Test fun mailAndChatResultsHaveTheShapeTheCardsRead() {
        val list = response("mail check").getValue("card").jsonObject; assertEquals("mail_list", GoogleModel.text(list, "kind"))
        val first = list.getValue("threads").jsonArray[0].jsonObject; assertTrue(GoogleModel.text(first, "subject")!!.isNotBlank()); assertEquals(JsonPrimitive(true), first["unread"])
        assertEquals("mail_thread", GoogleModel.text(response("mail read").getValue("card").jsonObject, "kind"))
        assertEquals("alex.kim@example.test", GoogleModel.text(response("mail recipients").getValue("card").jsonObject.getValue("candidates").jsonArray[0].jsonObject, "email"))
        assertEquals("chat_messages", GoogleModel.text(response("chat read").getValue("card").jsonObject, "kind"))
        val chat = action("chat send review").getValue("preview").jsonObject.getValue("chatPreview").jsonObject
        assertEquals("Design", GoogleModel.text(chat, "conversation")); assertEquals("Running ten minutes late.", GoogleModel.text(chat, "text")); assertEquals("conversation_unknown", code("chat send unknown space"))
        assertEquals("succeeded", GoogleModel.text(action("chat send done"), "status"))
        val status = response("status").getValue("disclosure").jsonObject
        assertEquals("google_disclosure_v1", GoogleModel.text(status, "version")); assertTrue(GoogleModel.text(status, "text")!!.contains("never sends an email"))
    }
    @Test fun theConversationIsVerbatimInMemoryAndClearsWhenTheSessionEnds() {
        var log = SessionRecord().input("Find ").input("coffee near me").endTurn().output("There are two ").output("cafés nearby.").card("Places")
        assertEquals(listOf("user" to "Find coffee near me", "orbit" to "There are two cafés nearby.", "card" to "Places"), log.entries.map { it.role to it.text })
        assertEquals(setOf(1, 2, 3), log.entries.map { it.id }.toSet())
        log = log.clear(); assertTrue(log.entries.isEmpty())
        assertEquals(1, SessionRecord().input("").input("x").entries.size)
    }
    @org.junit.Test fun onlyMapsCardsHaveAFooter() {
        listOf("places", "route", "weather").forEach { org.junit.Assert.assertTrue(it, GoogleModel.cardHasFooter(it)) }
        listOf("note", "checklist", "chart", "mail_list", "mail_thread", "chat_messages", "memory", "task", "reminder").forEach { org.junit.Assert.assertFalse(it, GoogleModel.cardHasFooter(it)) }
    }
}
