package com.orbit.app

import java.net.URI
import java.net.URISyntaxException
import java.net.URLEncoder

/** Only web browsing is allowed; no arbitrary app, intent, file, or script schemes. */
object ChromeDestination {
    fun resolve(action: String, url: String? = null, query: String? = null): String? {
        return when (action) {
            "open" -> {
                require(query.isNullOrBlank()) { "Use search for a search query." }
                val value = url?.trim().orEmpty()
                if (value.isEmpty()) null else {
                    val explicit = value.contains("://") || Regex("^https?:", RegexOption.IGNORE_CASE).containsMatchIn(value)
                    val candidate = if (explicit) value else "https://$value"
                    val checked = UrlRules.safe(candidate)
                    require(checked != null) { "Use an HTTP or HTTPS website address without spaces or embedded credentials." }
                    val normalized = checked.substringBefore("://").lowercase() + "://" + checked.substringAfter("://")
                    val ascii = try { URI(normalized).toASCIIString() } catch (_: URISyntaxException) { null }
                    require(ascii != null) { "That website address has characters Chrome can't open." }
                    ascii
                }
            }
            "search" -> {
                require(url.isNullOrBlank()) { "Choose a website or a search query." }
                val value = query?.trim().orEmpty()
                require(!TextRules.isBlank(value) && TextRules.length(value) <= 512) { "Use a search query between 1 and 512 characters." }
                "https://www.google.com/search?q=" + URLEncoder.encode(value, "UTF-8")
            }
            else -> throw IllegalArgumentException("Choose open or search.")
        }
    }
}
