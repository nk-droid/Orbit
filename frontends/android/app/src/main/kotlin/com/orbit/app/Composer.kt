package com.orbit.app

/** The message box rules (R8): 2000 characters counted as code points, a counter from 1800, and a visible refusal instead of a silent cut. */
object Composer {
    const val LIMIT = 2000
    const val COUNTER_FROM = 1800
    const val TOO_LONG = "That message is longer than 2000 characters. Shorten it and send it again."
    const val BUSY = "Orbit is still busy with your last message. Try again in a moment."
    /** "1950/2000" once the text is 1800 characters or more, otherwise null. */
    fun counter(text: String): String? = TextRules.length(text).let { if (it >= COUNTER_FROM) "$it/$LIMIT" else null }
    fun overLimit(text: String): Boolean = TextRules.length(text) > LIMIT
    /** Why [text] can't be sent, or null when it can. */
    fun problem(text: String): String? = if (TextRules.isBlank(text)) "" else if (overLimit(text)) TOO_LONG else null
    /** What the box shows after a failed send: the old text comes back only when the box is still empty; typed text is never merged with it. */
    fun restore(current: String, failedText: String): String = if (current.isEmpty()) failedText else current
}
