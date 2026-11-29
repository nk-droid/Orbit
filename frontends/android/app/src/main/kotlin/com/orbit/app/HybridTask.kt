package com.orbit.app

import android.content.Context
import com.google.firebase.FirebaseApp
import com.google.firebase.ai.FirebaseAI
import com.google.firebase.ai.InferenceMode
import com.google.firebase.ai.InferenceSource
import com.google.firebase.ai.OnDeviceConfig
import com.google.firebase.ai.type.PublicPreviewAPI
import com.google.firebase.ai.type.GenerativeBackend
import com.google.firebase.ai.type.Schema
import com.google.firebase.ai.type.content
import com.google.firebase.ai.type.generationConfig
import kotlinx.serialization.json.*

/**
 * Runner for short, one-shot tasks (spec: .kiro/specs/hybrid-inference). Gemini Nano on this phone through Firebase AI
 * Logic when AICore has it (GeminiNano.ready); otherwise the task's cloud model when "Use the cloud…" allows it, the same
 * routing as web and macOS. Local requests use PREFER_ON_DEVICE when the cloud is allowed and ONLY_ON_DEVICE when it
 * isn't, and every result is labelled from the SDK's inferenceSource. No tools, no history, one request per call.
 */
@OptIn(PublicPreviewAPI::class)
object HybridTask {
    class Failure(val code: String, message: String) : IllegalStateException(message)  // Plain.of shows only these messages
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
        val cloudName = cloudModel ?: configured?.takeIf { it != "job" }
        val localReady = HybridTaskModel.PLATFORM in ((task["local"] as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList()) && GeminiNano.ready
        val route = HybridTaskModel.route(name, HybridTaskModel.PLATFORM, localReady = localReady, chars = prompt.length, fallback = fallback)
        if (route == "refuse") throw if (HybridTaskModel.PLATFORM !in ((task["platforms"] as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList())) Failure("unsupported", "This isn’t available on this phone.")
            else Failure("local_unavailable", "This phone can’t run it on the device, and using the cloud is turned off in Settings.")
        val mode = when (HybridTaskModel.mode(route, fallback && cloudName != null)) {
            "only_in_cloud" -> InferenceMode.ONLY_IN_CLOUD; "prefer_on_device" -> InferenceMode.PREFER_ON_DEVICE; else -> InferenceMode.ONLY_ON_DEVICE
        }
        val tokens = task["maxOutputTokens"]?.jsonPrimitive?.intOrNull ?: 256
        val system = instruction ?: task["instruction"]?.jsonPrimitive?.contentOrNull.orEmpty()
        suspend fun generate(inference: InferenceMode): Pair<String, String> {
            // Gemini Nano's request carries the instruction inline; the cloud request uses a system instruction.
            val local = inference != InferenceMode.ONLY_IN_CLOUD
            val model = FirebaseAI.getInstance(FirebaseApp.getInstance(), GenerativeBackend.googleAI(), true).generativeModel(cloudName ?: NANO_ONLY,
                generationConfig = generationConfig { maxOutputTokens = tokens; if (schema != null) { responseMimeType = "application/json"; responseSchema = schema } },
                systemInstruction = if (local) null else content { text(system) },
                onDeviceConfig = OnDeviceConfig(mode = inference, maxOutputTokens = tokens))
            val reply = try { model.generateContent(if (local) "$system\n\n$prompt" else prompt) }
                catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
                catch (failure: Exception) { throw Failure("failed", Plain.of(failure, "The model couldn’t finish this. Try again.")) }
            val source = when (reply.inferenceSource) { InferenceSource.ON_DEVICE -> "on_device"; InferenceSource.IN_CLOUD -> "in_cloud"; else -> if (inference == InferenceMode.ONLY_ON_DEVICE) "on_device" else "in_cloud" }
            return reply.text.orEmpty() to source
        }
        var (text, source) = generate(mode)
        var value = HybridTaskModel.check(name, text, validate)
        if (value == null && source == "on_device" && task["retryInCloudOnInvalid"]?.jsonPrimitive?.booleanOrNull == true && fallback && cloudName != null) {
            val retry = generate(InferenceMode.ONLY_IN_CLOUD); text = retry.first; source = retry.second; value = HybridTaskModel.check(name, text, validate)
        }
        value ?: throw Failure("invalid_output", "The model’s answer wasn’t usable. Nothing was changed.")
        return Result(value, source, if (source == "on_device") GeminiNano.modelName.ifEmpty { "gemini-nano" } else cloudName ?: "gemini-nano")
    }
    private const val NANO_ONLY = "gemini-3.8-flash"  // the SDK requires a name; ONLY_ON_DEVICE never calls it
}
