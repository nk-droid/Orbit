package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
class FilePreviewContractTest {
    private val steps = Json.parseToJsonElement(File(System.getProperty("orbit.filePreviewContract")!!).readText()).jsonObject.getValue("steps").jsonArray.map { it.jsonObject }
    private fun step(name: String) = steps.first { it.getValue("name").jsonPrimitive.content == name }
    private fun preview(name: String) = GoogleModel.filePreview(step(name).getValue("response").jsonObject.getValue("preview"))!!
    @Test fun previewKindsMapToViewers() {
        assertEquals("image", preview("image preview").kind)
        assertEquals("pdf", preview("google doc preview").kind)
        assertEquals("pdf", preview("office preview").kind)
        assertEquals("Report.docx", preview("office preview").name)
        assertEquals("doc", preview("markdown preview").kind)
        assertEquals("doc", preview("gmail html preview").kind)
        assertEquals("gmail", preview("gmail html preview").source)
        assertEquals("pdf", preview("gmail octet-stream pdf").kind)
        assertEquals("other", preview("svg preview").kind)
    }
    @Test fun openUrlsPassTheGoogleHostCheck() {
        assertEquals("https://drive.google.com/file/d/img1/view", preview("image preview").openUrl)
        assertEquals("https://docs.google.com/document/d/doc1/edit", preview("google doc preview").openUrl)
        assertNull(GoogleModel.filePreview(buildJsonObject { put("previewId", "x"); put("openUrl", "https://evil.com/a") })!!.openUrl)
        assertEquals("other", GoogleModel.filePreview(buildJsonObject { put("previewId", "x"); put("kind", "weird") })!!.kind)
        assertNull(GoogleModel.filePreview(buildJsonObject { put("kind", "pdf") }))
    }
    @Test fun detailAndLabels() {
        assertEquals("PDF", GoogleModel.fileDetail(preview("google doc preview")))
        assertEquals("Image · 70 B", GoogleModel.fileDetail(preview("image preview")))
        assertEquals("2.0 MB", GoogleModel.sizeText(2L * 1024 * 1024))
        assertEquals("Open in Gmail", GoogleModel.openLabel("gmail")); assertEquals("Open in Google Drive", GoogleModel.openLabel("drive"))
    }
    @Test fun contentRecordsMatchKinds() {
        assertEquals("image/png", step("image content").getValue("response").jsonObject.getValue("contentType").jsonPrimitive.content)
        assertEquals("application/pdf", step("office content").getValue("response").jsonObject.getValue("contentType").jsonPrimitive.content)
        val doc = step("markdown content").getValue("response").jsonObject
        assertEquals("doc", doc.getValue("kind").jsonPrimitive.content)
        assertNotNull(RichText.docOf(doc["doc"]))
    }
    @Test fun errorsShowTheBackendMessage() {
        listOf("svg content refused", "too large", "missing attachment", "other user's preview").forEach { name ->
            val response = step(name).getValue("response").jsonObject
            assertEquals(name, response.getValue("detail").jsonObject.getValue("message").jsonPrimitive.content, GoogleModel.previewError(response.toString()))
        }
        assertTrue(GoogleModel.previewError(step("invalid file id").getValue("response").toString()).contains("can't be previewed"))
        assertTrue(GoogleModel.previewError(null).contains("Open it in Google"))
    }
    @Test fun fileViewKindIsKnownAndUnknownStillFallsBack() {
        assertTrue("file" in GoogleModel.viewKinds)
        fun row(view: String) = Json.parseToJsonElement("""{"status":"succeeded","result":{"view":$view}}""").jsonObject
        assertNotNull(GoogleModel.viewOf(row("""{"kind":"file","previewId":"p","name":"a.pdf"}""")))
        assertNull(GoogleModel.viewOf(row("""{"kind":"mystery"}""")))
        assertEquals("a.pdf", GoogleModel.viewTitle(row("""{"kind":"file","name":"a.pdf"}""").getValue("result").jsonObject.getValue("view").jsonObject))
    }
    @Test fun gmailChipsFollowFilesAndPostOnlyWithAConnection() {
        val message = Json.parseToJsonElement("""{"attachments":["a.pdf"],"files":[{"name":"a.pdf","mimeType":"application/pdf","size":44,"messageId":"m1","attachmentId":"at1"},{"name":"bad","messageId":"","attachmentId":"x"}]}""")
        val files = GoogleModel.mailFiles(message)
        assertEquals(1, files.size)
        val body = GoogleModel.gmailPreviewBody("c1", files[0])!!
        assertEquals("gmail", body.getValue("source").jsonPrimitive.content); assertEquals("at1", body.getValue("attachmentId").jsonPrimitive.content)
        assertNull(GoogleModel.gmailPreviewBody(null, files[0]))
        assertTrue(GoogleModel.mailFiles(Json.parseToJsonElement("""{"attachments":["old"]}""")).isEmpty())
    }
    @Test fun chipsPostOnlyOnTap() {
        val source = File(System.getProperty("orbit.cardSources")!!, "FilePreviewUi.kt").readText()
        assertEquals(1, Regex("previewFile\\(").findAll(source).count())
        assertTrue(source.indexOf("onClick = {") < source.indexOf("previewFile("))
    }
}
