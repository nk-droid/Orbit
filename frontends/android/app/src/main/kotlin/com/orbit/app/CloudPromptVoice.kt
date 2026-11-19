package com.orbit.app

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import com.google.firebase.FirebaseApp
import com.google.firebase.ai.FirebaseAI
import com.google.firebase.ai.type.*
import kotlinx.coroutines.*
import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** Speaks a fixed Orbit prompt in the cloud voice; `done(false)` means the caller should use the system voice. */
interface PromptSpeaker { fun speak(text: String, ended: () -> Unit = {}, done: (Boolean) -> Unit); fun stop() }

/** Pure rules for spoken account prompts, shared with JVM tests. */
object PromptAudio {
    /** The only texts that may be sent for cloud speech before sign-in: Orbit's own fixed prompts, never user input. */
    fun prompts(journey: Map<String, String>): Set<String> = journey.values.toSet() + (journey.getValue("greeting") + " " + journey.getValue("name"))

    /** Returns (sample rate, 16-bit mono PCM) from a WAV file or a raw `audio/L16;rate=…` payload. */
    fun pcm(bytes: ByteArray, mime: String): Pair<Int, ByteArray> {
        if (bytes.size >= 12 && String(bytes, 0, 4, Charsets.US_ASCII) == "RIFF" && String(bytes, 8, 4, Charsets.US_ASCII) == "WAVE") {
            val buffer = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
            var rate = 24_000; var at = 12
            while (at + 8 <= bytes.size) {
                val id = String(bytes, at, 4, Charsets.US_ASCII); val size = buffer.getInt(at + 4)
                if (id == "fmt " && at + 16 <= bytes.size) rate = buffer.getInt(at + 12)
                if (id == "data") return rate to bytes.copyOfRange(at + 8, minOf(bytes.size, at + 8 + size.coerceAtLeast(0)))
                at += 8 + size + (size and 1)
            }
            error("The speech audio has no data.")
        }
        val rate = Regex("rate=(\\d+)", RegexOption.IGNORE_CASE).find(mime)?.groupValues?.get(1)?.toInt() ?: 24_000
        return rate to bytes
    }
}

/**
 * Orbit's fixed account prompts in Orbit's voice, via Firebase AI Logic text-to-speech.
 * Needs App Check only (no account yet). Each prompt is synthesised once per process.
 */
@OptIn(PublicPreviewAPI::class)
class CloudPromptVoice : PromptSpeaker {
    private val allowed = JSONObject(BuildConfig.ACCOUNT_JOURNEY).let { json -> PromptAudio.prompts(json.keys().asSequence().associateWith(json::getString)) }
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val cache = mutableMapOf<String, Pair<Int, ByteArray>>()
    private var job: Job? = null
    private var track: AudioTrack? = null
    private val model by lazy {
        FirebaseAI.getInstance(FirebaseApp.getInstance(), GenerativeBackend.googleAI(), true).generativeModel(BuildConfig.PROMPT_MODEL, generationConfig = generationConfig {
            responseModalities = listOf(ResponseModality.AUDIO); speechConfig = SpeechConfig(Voice(BuildConfig.LIVE_VOICE))
        })
    }

    override fun stop() { job?.cancel(); job = null; track?.let { runCatching { it.stop() }; it.release() }; track = null }

    override fun speak(text: String, ended: () -> Unit, done: (Boolean) -> Unit) {
        stop()
        if (text !in allowed) { done(false); return }
        job = scope.launch {
            val audio = try {
                cache[text] ?: withTimeout(8_000) {
                    val response = model.generateContent(content { text(text, SpeechMetadata(style = BuildConfig.PROMPT_STYLE)) })
                    val part = response.candidates.firstOrNull()?.content?.parts?.filterIsInstance<InlineDataPart>()?.firstOrNull { it.mimeType.startsWith("audio/") } ?: error("No speech was returned.")
                    withContext(Dispatchers.Default) { PromptAudio.pcm(part.inlineData, part.mimeType) }
                }.also { cache[text] = it }
            } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { done(false); return@launch }
            val (rate, pcm) = audio
            val played = runCatching {
                AudioTrack.Builder()
                    .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(pcm.size.coerceAtLeast(2)).build()
                    .also { it.write(pcm, 0, pcm.size); it.play(); track = it }
            }.isSuccess
            done(played)
            if (played) { delay(pcm.size * 500L / rate + 150); ended() }
        }
    }
    fun close() { stop(); scope.cancel() }
}
