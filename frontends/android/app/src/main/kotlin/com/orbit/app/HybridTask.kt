package com.orbit.app

import android.content.Context
import com.google.firebase.FirebaseApp
import com.google.firebase.ai.FirebaseAI
import com.google.firebase.ai.type.GenerativeBackend
import com.google.firebase.ai.type.Schema
import com.google.firebase.ai.type.content
import com.google.firebase.ai.type.generationConfig
import kotlinx.serialization.json.*

/**
 * Runner for short, one-shot, cloud-allowed tasks. On Android every task runs on the task's cloud model through
 * Firebase AI Logic (App Check), because this release has no local text model (decision D1). The same routing as web
 * and macOS decides, so the "Use the cloud…" setting off means nothing runs. No tools, no history, one request per call.
 */
object HybridTask {
    class Failure(val code: String, message: String) : Exception(message)
    data class Result(val value: JsonElement, val source: String, val model: String)
    private const val PREFS = "orbit-hybrid"
    @Volatile private var app: Context? = null
    /** Called once at start-up so the runner can read the per-device setting. */
    fun install(context: Context) { app = context.applicationContext }
    fun cloudFallbackAllowed(context: Context? = app) = context == null || context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean("cloudFallback", true)
    fun setCloudFallback(context: Context, allowed: Boolean) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean("cloudFallback", allowed).apply()

    suspend fun run(name: String, prompt: String, instruction: String? = null, cloudModel: String? = null, schema: Schema? = null,
                    validate: (JsonElement) -> Boolean = { true }): Result {
        val task = HybridTaskModel.task(name) ?: throw Failure("unsupported", "Orbit doesn’t know this task.")
        val fallback = cloudFallbackAllowed()
        val configured = (task["cloudModel"] as? JsonPrimitive)?.contentOrNull
        when (HybridTaskModel.route(name, HybridTaskModel.PLATFORM, localReady = false, chars = prompt.length, fallback = fallback)) {
            "cloud" -> {}
            else -> throw if (HybridTaskModel.PLATFORM !in ((task["platforms"] as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList())) Failure("unsupported", "This isn’t available on this phone.")
                else Failure("local_unavailable", "This phone can’t run it on the device, and using the cloud is turned off in Settings.")
        }
        val modelName = cloudModel ?: configured?.takeIf { it != "job" } ?: throw Failure("unsupported", "No cloud model is set for this task.")
        val tokens = task["maxOutputTokens"]?.jsonPrimitive?.intOrNull ?: 256
        val model = FirebaseAI.getInstance(FirebaseApp.getInstance(), GenerativeBackend.googleAI(), true).generativeModel(modelName,
            generationConfig = generationConfig { temperature = 0f; maxOutputTokens = tokens; if (schema != null) { responseMimeType = "application/json"; responseSchema = schema } },
            systemInstruction = content { text(instruction ?: task["instruction"]?.jsonPrimitive?.contentOrNull.orEmpty()) })
        val reply = try { model.generateContent(prompt) } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled } catch (failure: Exception) { throw Failure("failed", failure.message ?: "The model couldn’t finish this. Try again.") }
        val value = HybridTaskModel.check(name, reply.text.orEmpty(), validate) ?: throw Failure("invalid_output", "The model’s answer wasn’t usable. Nothing was changed.")
        return Result(value, "in_cloud", modelName)
    }
}
