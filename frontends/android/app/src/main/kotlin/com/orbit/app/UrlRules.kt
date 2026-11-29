package com.orbit.app

/** The one web-address check for Android (rule R7). It never throws; anything it does not accept is null. */
object UrlRules {
    const val MAX_LENGTH = 2048
    private val scheme = Regex("^([A-Za-z][A-Za-z0-9+.-]*):")
    /** The trimmed address when it is an http or https URL with a host, an optional port from 1 to 65535, no credentials, no spaces, control, bidirectional or zero-width characters, and at most 2048 characters. Otherwise null. */
    fun safe(raw: String?): String? {
        val value = raw?.trim() ?: return null
        if (value.isEmpty() || value.length > MAX_LENGTH) return null
        if (value.any { it == '\\' || Character.isWhitespace(it) || Character.isSpaceChar(it) } || TextRules.hasHidden(value)) return null
        val match = scheme.find(value) ?: return null
        if (match.groupValues[1].lowercase() !in listOf("http", "https")) return null
        val rest = value.substring(match.value.length)
        if (!rest.startsWith("//")) return null
        val authority = rest.substring(2).takeWhile { it != '/' && it != '?' && it != '#' }
        if (authority.isEmpty() || authority.contains('@')) return null
        return if (hostAndPortOk(authority)) value else null
    }
    /** Adds https:// to a plain dotted host ("example.com", "example.com:8080/a"). Anything else, such as "javascript:1", is left for [safe] to refuse. */
    fun withHttps(raw: String?): String? {
        val value = raw?.trim() ?: return null
        return if (plainHost.matches(value.takeWhile { it != '/' && it != '?' && it != '#' })) "https://$value" else value
    }
    private val plainHost = Regex("[^:/?#@]+\\.[^:/?#@]+(:\\d+)?")
    private fun hostAndPortOk(authority: String): Boolean {
        val host: String; val port: String?
        if (authority.startsWith("[")) {
            val end = authority.indexOf(']'); if (end < 0) return false
            host = authority.substring(1, end)
            val tail = authority.substring(end + 1)
            if (tail.isNotEmpty() && !tail.startsWith(":")) return false
            port = tail.removePrefix(":").takeIf { tail.isNotEmpty() }
            if (host.isEmpty() || !Regex("[0-9A-Fa-f:.]+").matches(host) || !host.contains(':')) return false
        } else {
            val split = authority.lastIndexOf(':')
            host = if (split >= 0) authority.substring(0, split) else authority
            port = if (split >= 0) authority.substring(split + 1) else null
            if (host.isEmpty() || host.startsWith(".") || host.none { it.isLetterOrDigit() }) return false
            // Letters, digits, dot, hyphen and underscore, plus any non-ASCII letter (internationalised names).
            if (host.any { it.code < 0x80 && !(it.isLetterOrDigit() || it == '.' || it == '-' || it == '_') }) return false
        }
        if (port != null && (!Regex("[0-9]{1,5}").matches(port) || port.toInt() !in 1..65535)) return false
        return true
    }
}
