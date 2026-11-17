package com.orbit.app

import org.junit.Assert.*
import org.junit.Test

class ListeningPolicyTest {
    @Test fun wakeRequiresTheWholePhraseAndConfidentWords() {
        assertTrue(ListeningPolicy.wakeMatches("hey orbit", listOf("hey" to 0.98, "orbit" to 0.94)))
        for (text in listOf("orbit", "hey", "hey [unk]", "[unk] hey orbit", "say hey orbit", "hey orbit open chrome", "")) {
            assertFalse(text, ListeningPolicy.wakeMatches(text, listOf("hey" to 1.0, "orbit" to 1.0)))
        }
        assertFalse(ListeningPolicy.wakeMatches("hey orbit", emptyList()))
        assertFalse(ListeningPolicy.wakeMatches("hey orbit", listOf("hey" to 0.99, "orbit" to 0.4)))
        assertFalse(ListeningPolicy.wakeMatches("hey orbit", listOf("hey" to Double.NaN, "orbit" to 1.0)))
    }
    @Test fun serviceLivesOnlyForExplicitBackgroundActivity() {
        assertFalse(ListeningPolicy.keepService(false, false, true))
        assertFalse(ListeningPolicy.keepService(true, false, false))
        assertTrue(ListeningPolicy.keepService(true, false, true))
        assertTrue(ListeningPolicy.keepService(true, true, false))
        // Notification Stop disarms wake and ends Live; no idle service survives it.
        assertFalse(ListeningPolicy.keepService(true, false, false))
    }
    @Test fun idleTimeoutNeverCutsOffWorkingOrSpeaking() {
        assertTrue(ListeningPolicy.returnToWake(true, true, 30_000))
        assertFalse(ListeningPolicy.returnToWake(true, true, 29_999))
        assertFalse(ListeningPolicy.returnToWake(true, false, 120_000))
        assertFalse(ListeningPolicy.returnToWake(false, true, 120_000))
    }
    @Test fun sameBootRecoveryRequiresAndroidRestartAndUnchangedConsent() {
        fun restore(systemRestart: Boolean = true, armed: Boolean = true, owner: String? = "alice", currentOwner: String? = "alice", savedBoot: Int = 12, currentBoot: Int = 12, userStopped: Boolean = false) =
            ListeningPolicy.restoreWake(systemRestart, armed, owner, currentOwner, savedBoot, currentBoot, userStopped)
        assertTrue(restore())
        assertFalse("Opening the app never silently re-arms the microphone", restore(systemRestart = false))
        assertFalse("Stop disarms recovery", restore(armed = false))
        assertFalse("Force-stop / Android user Stop is a hard stop", restore(userStopped = true))
        assertFalse("A reboot invalidates the ticket", restore(currentBoot = 13))
        assertFalse("An unreadable boot identity fails closed", restore(savedBoot = -1, currentBoot = -1))
        assertFalse("Signing out invalidates recovery", restore(currentOwner = null))
        assertFalse("Another account never inherits microphone consent", restore(currentOwner = "bob"))
    }
}
