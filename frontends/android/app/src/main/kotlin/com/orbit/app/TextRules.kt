package com.orbit.app
import java.text.BreakIterator

/** Shared text rules: what counts as empty, how long a text is, and how it is shortened (rules R5 and R6). */
object TextRules {
    private val hollow = setOf(0x3164, 0x115F, 0x1160, 0xFFA0)
    /** A code point that shows nothing: whitespace, a space separator, a format character (Unicode Cf) or a Hangul filler. */
    fun isInvisible(cp: Int): Boolean = Character.isWhitespace(cp) || Character.isSpaceChar(cp) || Character.getType(cp) == Character.FORMAT.toInt() || cp in hollow || Character.isISOControl(cp)
    /** True when the text has no visible character. */
    fun isBlank(text: String?): Boolean = text == null || text.codePoints().allMatch { isInvisible(it) }
    /** Length in code points, which is what every limit counts. */
    fun length(text: String): Int = text.codePointCount(0, text.length)
    /** Trimmed of leading and trailing invisible characters. */
    fun trim(text: String): String {
        var start = 0; var end = text.length
        while (start < end) { val cp = text.codePointAt(start); if (isInvisible(cp)) start += Character.charCount(cp) else break }
        while (end > start) { val cp = text.codePointBefore(end); if (isInvisible(cp)) end -= Character.charCount(cp) else break }
        return text.substring(start, end)
    }
    private fun boundaryAtOrBefore(text: String, index: Int): Int {
        if (index <= 0) return 0
        if (index >= text.length) return text.length
        val iterator = BreakIterator.getCharacterInstance(); iterator.setText(text)
        val cut = if (iterator.isBoundary(index)) index else iterator.preceding(index)
        // Never split a surrogate pair, even when the iterator has no grapheme data.
        val safe = if (cut in 1 until text.length && Character.isLowSurrogate(text[cut]) && Character.isHighSurrogate(text[cut - 1])) cut - 1 else cut
        return if (safe <= 0) (if (index in 1 until text.length && Character.isLowSurrogate(text[index]) && Character.isHighSurrogate(text[index - 1])) index - 1 else index) else safe
    }
    /** At most [max] code points, cut at a grapheme boundary (never inside a surrogate pair or an emoji sequence). */
    fun take(text: String, max: Int): String {
        if (max <= 0) return ""
        if (length(text) <= max) return text
        return text.substring(0, boundaryAtOrBefore(text, text.offsetByCodePoints(0, max)))
    }
    /** The last [max] code points, starting at a grapheme boundary. */
    fun takeLast(text: String, max: Int): String {
        if (max <= 0) return ""
        val count = length(text)
        if (count <= max) return text
        val start = text.offsetByCodePoints(0, count - max)
        if (start >= text.length) return ""
        val iterator = BreakIterator.getCharacterInstance(); iterator.setText(text)
        val cut = if (iterator.isBoundary(start)) start else iterator.following(start).let { if (it == BreakIterator.DONE) text.length else it }
        return text.substring(cut)
    }
    private fun isHidden(cp: Int) = cp in 0x202A..0x202E || cp in 0x2066..0x2069 || cp == 0x200E || cp == 0x200F || cp == 0x061C || cp in 0x200B..0x200D || cp == 0x2060 || cp == 0xFEFF
    /** A name safe to show: bidirectional controls, zero-width characters and other control characters removed. */
    fun cleanName(text: String): String {
        val out = StringBuilder()
        text.codePoints().forEach { cp -> if (!isHidden(cp) && !Character.isISOControl(cp)) out.appendCodePoint(cp) }
        return out.toString().trim()
    }
    /** Same set [cleanName] strips, for URL checks. */
    fun hasHidden(text: String): Boolean = text.codePoints().anyMatch { isHidden(it) || Character.isISOControl(it) }
}

/** Plain messages: the user and the model never see field names or raw exception text (rule R4). */
object Plain {
    private val internal = Regex("""dueLocal|utcOffset|delayMinutes|argumentsJson|paramsJson|changesJson|outputJson|operationId|connectionId|toolName|cardId|dueAt|JSON|Exception|org\.json|java\.|kotlin\.|value out of range|\bnull\b|Index \d|at index|not found in|must be a|Unable to|Invalid (?:value|int|long)""", RegexOption.IGNORE_CASE)
    const val FALLBACK = "That didn't work. Check what you asked for and try again."
    /** True when [message] is plain text meant for people. */
    fun isPlain(message: String?): Boolean = !message.isNullOrBlank() && message.length <= 400 && !internal.containsMatchIn(message)
    /** The message of one of Orbit's own checks (require/check) when it is plain, otherwise [fallback]. Library exceptions never pass. */
    fun of(cause: Throwable, fallback: String = FALLBACK): String {
        val own = (cause is IllegalArgumentException && cause !is NumberFormatException) || cause is IllegalStateException
        return if (own && cause !is java.time.DateTimeException && isPlain(cause.message)) cause.message!! else fallback
    }
}
