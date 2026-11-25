package com.orbit.app
import android.content.Context
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import java.util.Locale

/**
 * Reads local screen answers aloud with a voice installed on this phone. Network voices are never chosen, and
 * network synthesis is switched off, so the answer stays on the device. With no on-device voice, nothing is spoken.
 */
class LocalSpeaker(context: Context, private val onUnavailable: (String) -> Unit = {}) {
    private var ready = false
    private var last = ""
    private var waiting: String? = null
    private var speaking = false
    private val engine: TextToSpeech = TextToSpeech(context.applicationContext) { status ->
        ready = status == TextToSpeech.SUCCESS && pickLocalVoice()
        if (!ready) onUnavailable("No on-device voice is installed, so answers are shown but not read aloud.")
        else waiting?.let { waiting = null; speak(it) }
    }
    init {
        engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) {}
            override fun onDone(id: String?) { speaking = false; waiting?.let { waiting = null; speak(it) } }
            @Deprecated("Deprecated in Java") override fun onError(id: String?) { speaking = false }
        })
    }
    private fun pickLocalVoice(): Boolean {
        val language = Locale.getDefault().language
        val voices = runCatching { engine.voices }.getOrNull().orEmpty().filter { !it.isNetworkConnectionRequired && TextToSpeech.Engine.KEY_FEATURE_NETWORK_SYNTHESIS !in it.features }
        val best = compareByDescending<Voice> { it.quality }.thenBy { it.latency }
        // Highest quality first (Voice.QUALITY_VERY_HIGH sounds the most natural), then the quickest to start.
        val voice: Voice = voices.filter { it.locale == Locale.getDefault() }.sortedWith(best).firstOrNull() ?: voices.filter { it.locale.language == language }.sortedWith(best).firstOrNull() ?: voices.sortedWith(best).firstOrNull() ?: return false
        return engine.setVoice(voice) == TextToSpeech.SUCCESS
    }
    /** Says the text unless it is the same as the last answer read (Watch mode repeats unchanged answers). */
    fun say(text: String) {
        val value = text.trim()
        if (value.isEmpty() || value == last) return
        last = value
        if (!ready || speaking) { waiting = value; return }
        speak(value)
    }
    private fun speak(value: String) {
        speaking = true
        val params = Bundle().apply { putString(TextToSpeech.Engine.KEY_FEATURE_NETWORK_SYNTHESIS, "false"); putString(TextToSpeech.Engine.KEY_FEATURE_EMBEDDED_SYNTHESIS, "true") }
        engine.speak(TextRules.take(value, 1200), TextToSpeech.QUEUE_FLUSH, params, "orbit-screen")
    }
    fun stop() { waiting = null; last = ""; speaking = false; engine.stop() }
    fun close() { stop(); engine.shutdown() }
}
