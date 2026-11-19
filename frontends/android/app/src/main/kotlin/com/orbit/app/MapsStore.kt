package com.orbit.app
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.*
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.util.UUID
/** The google_maps tool: Maps Experience agent tools through the Orbit backend. The API key never reaches the app. */
class MapsStore(private val owner: String, private val cards: TaskCardStore, private val location: LocationHelper) {
    private var disclosed = false
    private val links = mutableSetOf<String>()
    fun endSession() { disclosed = false; links.clear() }
    fun allowed(url: String) = url in links
    private fun current() { check(FirebaseAuth.getInstance().currentUser?.let { it.uid == owner && it.isEmailVerified } == true) { "The Orbit account changed. Ask again after signing in." } }
    private suspend fun request(body: JsonObject, retry: Boolean = true): Pair<Int, JsonObject> {
        current()
        val token = FirebaseAuth.getInstance().currentUser!!.getIdToken(!retry).await().token ?: error("Sign in again.")
        val (code, text) = withContext(Dispatchers.IO) {
            val connection = URI(BuildConfig.API_BASE_URL + "/maps/tool").toURL().openConnection() as HttpURLConnection
            try {
                connection.instanceFollowRedirects = false; connection.connectTimeout = 15_000; connection.readTimeout = 45_000
                connection.requestMethod = "POST"; connection.doOutput = true
                connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("Content-Type", "application/json"); connection.setRequestProperty("Cache-Control", "no-store")
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
                val status = connection.responseCode
                status to ((if (status in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader(Charsets.UTF_8)?.use { it.readText().take(600_000) } ?: "{}")
            } finally { connection.disconnect() }
        }
        val json = runCatching { Json.parseToJsonElement(text).jsonObject }.getOrDefault(JsonObject(emptyMap()))
        if (code == 401 && retry && (json["detail"] as? JsonObject)?.get("code") == null) return request(body, false)
        return code to json
    }
    suspend fun tool(args: JSONObject): JSONObject = try {
        val input = Json.parseToJsonElement(args.toString()).jsonObject
        GoogleModel.checkMapsArgs(input)
        val operation = GoogleModel.text(input, "operation")!!
        if (operation == "open") {
            val url = GoogleModel.mapsUrl(GoogleModel.text(input, "placeUrl"))
            // Only a link Google returned in this session; a link the assistant made up is refused.
            if (url == null || url !in links) JSONObject().put("status", "error").put("error", "That link did not come from a Maps result. Use the Open in Google Maps link on the card.")
            else JSONObject().put("status", "requires_tap").put("note", "The card has an Open in Google Maps link. The user taps it.")
        } else {
            val near = input["nearMe"]?.jsonPrimitive?.booleanOrNull == true
            val place = if (near) location.coarse() else null
            if (place is CoarseLocation.Unavailable) JSONObject().put("status", "needs_area").put("error", place.message)
            else {
                val params = JsonObject(input.filterKeys { it !in listOf("operation", "nearMe", "placeUrl") } + (if (near) mapOf("near" to JsonPrimitive(true)) else emptyMap()))
                val body = buildJsonObject { put("operation", operation); put("operationId", UUID.randomUUID().toString()); put("params", params); if (place is CoarseLocation.Ok) put("nearMe", buildJsonObject { put("lat", place.lat); put("lng", place.lng) }) }
                val (status, json) = request(body)
                if (status != 200) {
                    val detail = json["detail"]; val code = GoogleModel.text(detail, "code")
                    JSONObject().put("status", if (code == "needs_area") "needs_area" else "error").put("code", code ?: "").put("error", GoogleModel.text(detail, "message") ?: (detail as? JsonPrimitive)?.contentOrNull ?: "Google Maps could not answer that.")
                } else {
                    val card = json.getValue("card").jsonObject
                    ((card["places"] as? JsonArray)?.flatMap { p -> listOf("placeUrl", "directionsUrl", "reviewsUrl").mapNotNull { GoogleModel.mapsUrl(GoogleModel.text(p, it)) } } ?: emptyList()).let(links::addAll)
                    GoogleModel.mapsUrl(GoogleModel.text(card, "openUrl"))?.let(links::add)
                    val kind = GoogleModel.text(card, "kind") ?: "places"
                    cards.recordGoogle(kind, when (kind) { "route" -> "Route · ${GoogleModel.text(card, "duration") ?: "Google Maps"}"; "weather" -> "Weather"; else -> "Places" }, card)
                    val first = !disclosed; disclosed = true
                    JSONObject(GoogleModel.mapsModelView(card, GoogleModel.text(json, "summary"), first).toString())
                }
            }
        }
    } catch (cancelled: CancellationException) { throw cancelled }
    catch (cause: Exception) { JSONObject().put("status", "error").put("error", cause.message ?: "Google Maps could not answer that.") }
}
