package com.orbit.app

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive

/** Spoken or typed phrases that end the conversation (shared/config/voice.json `endPhrases`). Only the user's own words are matched, never model output or tool arguments. */
object EndPhrases {
    val phrases: List<String> by lazy { Json.parseToJsonElement(BuildConfig.VOICE_END_PHRASES).jsonArray.map { normalize(it.jsonPrimitive.content) } }

    private const val EDGE = ".!?,;:…\"'“”‘’«»„‟`"
    /** Lowercase, straight quotes, then trailing and leading punctuation and quotes (. ! ? , ; : … and quotes of any style) and spaces dropped, inner spaces collapsed. */
    fun normalize(text: String): String {
        val value = text.lowercase().replace('’', '\'').replace('‘', '\'').replace('“', '"').replace('”', '"')
        return TextRules.trim(value).trim { it in EDGE || TextRules.isInvisible(it.code) }.replace(Regex("\\s+"), " ")
    }
}
fun isEndPhrase(text: String, phrases: List<String> = EndPhrases.phrases): Boolean = EndPhrases.normalize(text).let { it.isNotEmpty() && it in phrases }
