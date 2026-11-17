package com.orbit.app

/** Pure decisions shared by the service coordinator and its tests. */
object ListeningPolicy {
    const val WAKE_IDLE_MS = 30_000L
    fun keepService(background: Boolean, armed: Boolean, active: Boolean) = armed || (background && active)
    fun returnToWake(armed: Boolean, listening: Boolean, idleMs: Long) = armed && listening && idleMs >= WAKE_IDLE_MS
    fun restoreWake(systemRestart: Boolean, armed: Boolean, savedOwner: String?, currentOwner: String?, savedBoot: Int, currentBoot: Int, userStopped: Boolean): Boolean =
        systemRestart && armed && !userStopped && currentOwner != null && currentOwner == savedOwner && savedBoot >= 0 && savedBoot == currentBoot
    fun wakeMatches(text: String, words: List<Pair<String, Double>>): Boolean =
        text.trim().lowercase().split(Regex("\\s+")) == listOf("hey", "orbit") &&
            words.map { it.first } == listOf("hey", "orbit") &&
            words.all { it.second.isFinite() && it.second >= 0.75 }
}
