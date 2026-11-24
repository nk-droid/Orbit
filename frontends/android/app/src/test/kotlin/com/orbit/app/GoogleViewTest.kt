package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test

class GoogleViewTest {
    private fun obj(json: String) = Json.parseToJsonElement(json).jsonObject
    @Test fun onlyExactGoogleHttpsLinksOpen() {
        listOf("https://calendar.google.com/event?eid=1", "https://www.google.com/x", "https://docs.google.com/document/d/1", "https://mail.google.com/mail/#drafts", "https://meet.google.com/abc", "https://docs.google.com:443/d").forEach { assertEquals(it, GoogleModel.viewLink(it)) }
        listOf("http://docs.google.com/d", "https://evil.com/", "https://docs.google.com.evil.com/", "https://google.com/", "https://user@docs.google.com/d", "https://docs.google.com:8443/d",
            "https://sub.docs.google.com/", "javascript:alert(1)", "https://docs.google.com@evil.com/", "", "not a url", null).forEach { assertNull(it, GoogleModel.viewLink(it)) }
    }
    @Test fun viewShowsOnlyForSucceededKnownKinds() {
        fun row(status: String, view: String) = obj("""{"status":"$status","result":{"view":$view}}""")
        assertNotNull(GoogleModel.viewOf(row("succeeded", """{"kind":"rows","title":"Events","rows":[]}""")))
        assertNull(GoogleModel.viewOf(row("succeeded", """{"kind":"mystery"}""")))
        assertNull(GoogleModel.viewOf(row("pending", """{"kind":"rows"}""")))
        assertNull(GoogleModel.viewOf(obj("""{"status":"succeeded","result":{}}""")))
    }
    @Test fun titlesFollowTheView() {
        assertEquals("Mail", GoogleModel.viewTitle(obj("""{"kind":"mail_list","threads":[]}""")))
        assertEquals("Hello", GoogleModel.viewTitle(obj("""{"kind":"mail_thread","messages":[{"subject":"Hello"}]}""")))
        assertEquals("Email", GoogleModel.viewTitle(obj("""{"kind":"mail_thread","messages":[]}""")))
        assertEquals("Chat messages", GoogleModel.viewTitle(obj("""{"kind":"chat_messages"}""")))
        assertEquals("Events", GoogleModel.viewTitle(obj("""{"kind":"rows","title":"Events"}""")))
    }
    @Test fun modelResponseLosesTheViewOnly() {
        val response = obj("""{"status":"ok","action":{"id":"a","status":"succeeded","result":{"data":{"x":1},"view":{"kind":"text"}}}}""")
        val stripped = GoogleModel.withoutView(response)
        assertNull(stripped.getValue("action").jsonObject.getValue("result").jsonObject["view"])
        assertEquals("""{"x":1}""", stripped.getValue("action").jsonObject.getValue("result").jsonObject.getValue("data").toString())
        assertEquals("a", stripped.getValue("action").jsonObject.getValue("id").jsonPrimitive.content)
        assertNotNull(response.getValue("action").jsonObject.getValue("result").jsonObject["view"])
        val plain = obj("""{"status":"ok"}""")
        assertEquals(plain, GoogleModel.withoutView(plain))
    }
}
