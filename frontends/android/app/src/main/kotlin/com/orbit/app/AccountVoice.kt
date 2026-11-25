package com.orbit.app

import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import androidx.compose.runtime.*
import java.util.Locale

enum class AccountVoiceField { Name, Email }
fun accountDictation(value: String, email: Boolean): String {
    val prefix = if (email) "^(?:my email(?: address)? is|my address is|it is|it's)\\s+" else "^(?:my name is|call me|i am|i'm)\\s+"
    val text = value.trim().replace(Regex(prefix, RegexOption.IGNORE_CASE), "")
    return if (email) text.lowercase(Locale.ROOT).replace(Regex("\\s+at\\s+"), "@").replace(Regex("\\s+dot\\s+"), ".").replace(Regex("\\s+underscore\\s+"), "_").replace(Regex("\\s+(?:dash|hyphen)\\s+"), "-").replace(Regex("\\s+plus\\s+"), "+").replace(Regex("\\s+"), "").replace(Regex("[.,!?]+$"), "").let { TextRules.take(it, 254) } else TextRules.take(text, 80)
}

/**
 * Optional pre-account speech. Prompts may use the injected cloud speaker (Orbit's fixed texts only);
 * dictation stays on on-device recognition. This class never receives passwords.
 */
class AccountVoice(private val context: Context, private val cloud: PromptSpeaker? = null) : TextToSpeech.OnInitListener {
    var status by mutableStateOf(""); private set
    /** True while a prompt is being spoken (cloud or system voice), for the orb's speaking state. */
    var speaking by mutableStateOf(false); private set
    private var generation = 0
    private var recognizer: SpeechRecognizer? = null
    private var ready = false
    private var queued: String? = null
    private val handler = Handler(Looper.getMainLooper())
    private var deadline: Runnable? = null
    private val speech = TextToSpeech(context, this)
    override fun onInit(code: Int) {
        ready = code == TextToSpeech.SUCCESS
        if (ready) {
            speech.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
                override fun onStart(id: String?) { val current = id?.toIntOrNull(); handler.post { if (current == generation) speaking = true } }
                override fun onDone(id: String?) { val current = id?.toIntOrNull(); handler.post { if (current == generation) speaking = false } }
                @Deprecated("Required override") override fun onError(id: String?) { onDone(id) }
                override fun onStop(id: String?, interrupted: Boolean) { onDone(id) }
            })
            speech.language = Locale.getDefault(); queued?.let { prompt -> queued = null; speech.speak(prompt, TextToSpeech.QUEUE_FLUSH, null, generation.toString()) } }
    }
    fun stop() { generation++; deadline?.let(handler::removeCallbacks); deadline = null; queued = null; recognizer?.cancel(); recognizer?.destroy(); recognizer = null; speech.stop(); cloud?.stop(); speaking = false }
    fun speak(prompt: String) {
        stop(); status = ""
        val current = generation
        if (cloud != null) cloud.speak(prompt, ended = { if (current == generation) speaking = false }) { spoken -> if (current == generation) { if (spoken) speaking = true else systemSpeak(prompt) } } else systemSpeak(prompt)
    }
    private fun systemSpeak(prompt: String) {
        if (ready) speech.speak(prompt, TextToSpeech.QUEUE_FLUSH, null, generation.toString()) else queued = prompt
    }
    fun listen(field: AccountVoiceField, receive: (String) -> Unit) {
        stop()
        if (Build.VERSION.SDK_INT < 31 || !SpeechRecognizer.isOnDeviceRecognitionAvailable(context)) { status = "Local voice entry is unavailable on this device. You can type instead."; return }
        val current = generation
        val local = SpeechRecognizer.createOnDeviceSpeechRecognizer(context); recognizer = local
        local.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) { if (current == generation) status = "Listening. Say your ${if (field == AccountVoiceField.Name) "name" else "email using at and dot"}." }
            override fun onResults(results: Bundle?) {
                if (current != generation) return
                val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
                stop(); if (text.isNotBlank()) receive(accountDictation(text, field == AccountVoiceField.Email))
                status = "Review what I heard, then choose Continue."
            }
            override fun onError(error: Int) { if (current == generation) { stop(); status = "Could not hear that. Try again or type your answer." } }
            override fun onBeginningOfSpeech() {}; override fun onRmsChanged(rmsdB: Float) {}; override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {}; override fun onPartialResults(partialResults: Bundle?) {}; override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        status = "Preparing voice entry…"
        runCatching {
            local.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM).putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault().toLanguageTag()).putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false))
            deadline = Runnable { if (current == generation) { stop(); status = "Dictation ended. You can type or try again." } }.also { handler.postDelayed(it, 15_000) }
        }
            .onFailure { stop(); status = "Voice entry is unavailable. You can type instead." }
    }
    fun close() { stop(); speech.shutdown(); (cloud as? CloudPromptVoice)?.close() }
}
