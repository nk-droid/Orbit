package com.orbit.app

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive

/** Spoken or typed phrases that end the conversation (shared/config/voice.json `endPhrases`). Only the user's own words are matched, never model output or tool arguments. */
object EndPhrases {
    val phrases: List<String> by lazy { Json.parseToJsonElement(BuildConfig.VOICE_END_PHRASES).jsonArray.map { normalize(it.jsonPrimitive.content) } }

    /** Lowercase, trim, drop surrounding quotes and trailing . ! ?, collapse spaces. */
    fun normalize(text: String): String {
        var value = text.lowercase().replace('’', '\'').replace('‘', '\'').replace('“', '"').replace('”', '"').trim()
        while (true) {
            val next = value.trim().trimEnd('.', '!', '?').trim().removeSurrounding("\"").removeSurrounding("'").trim()
            if (next == value) break
            value = next
        }
        return value.replace(Regex("\\s+"), " ")
    }
}

fun isEndPhrase(text: String, phrases: List<String> = EndPhrases.phrases): Boolean = EndPhrases.normalize(text).let { it.isNotEmpty() && it in phrases }
