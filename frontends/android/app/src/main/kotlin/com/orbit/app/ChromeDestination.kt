package com.orbit.app

import java.net.URI
import java.net.URLEncoder

/** Only web browsing is allowed; no arbitrary app, intent, file, or script schemes. */
object ChromeDestination {
    fun resolve(action: String, url: String? = null, query: String? = null): String? {
        return when (action) {
            "open" -> {
                require(query.isNullOrBlank()) { "Use search for a search query." }
                val value = url?.trim().orEmpty()
                if (value.isEmpty()) null else {
                    require(value.length <= 2048 && value.none { it.isWhitespace() || it.isISOControl() || it == '\\' }) { "The website address is too long." }
                    val candidate = if (value.contains("://")) value else "https://$value"
                    val normalized = candidate.substringBefore("://").lowercase() + "://" + candidate.substringAfter("://")
                    val parsed = URI(normalized)
                    require(parsed.scheme.lowercase() in listOf("http", "https") && !parsed.host.isNullOrBlank() && parsed.userInfo == null && (parsed.port == -1 || parsed.port in 1..65535)) { "Use an HTTP or HTTPS website address without embedded credentials." }
                    parsed.toASCIIString()
                }
            }
            "search" -> {
                require(url.isNullOrBlank()) { "Choose a website or a search query." }
                val value = query?.trim().orEmpty()
                require(value.isNotEmpty() && value.length <= 512) { "Use a search query between 1 and 512 characters." }
                "https://www.google.com/search?q=" + URLEncoder.encode(value, "UTF-8")
            }
            else -> throw IllegalArgumentException("Choose open or search.")
        }
    }
}
