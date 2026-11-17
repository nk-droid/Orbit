package com.orbit.app

import android.app.ActivityManager
import android.app.ApplicationExitInfo
import android.content.Context
import android.os.Build
import android.provider.Settings

/** Only an Android sticky-service restart may consume this same-boot, account-bound consent. */
class WakeResumeStore(private val context: Context) {
    private val preferences = context.getSharedPreferences("orbit-wake-resume", Context.MODE_PRIVATE)
    private fun bootCount(): Int = runCatching { Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT) }.getOrDefault(-1)
    fun arm(owner: String): Boolean {
        val boot = bootCount()
        if (boot < 0) { clear(); return false }
        return preferences.edit().putBoolean("armed", true).putString("owner", owner).putInt("boot", boot).commit()
    }
    fun clear() { preferences.edit().clear().commit() }
    private fun userStoppedPreviousProcess(): Boolean {
        if (Build.VERSION.SDK_INT < 30) return false // Android itself suppresses sticky restarts after force-stop.
        return runCatching {
            val previous = context.getSystemService(ActivityManager::class.java)
                .getHistoricalProcessExitReasons(context.packageName, 0, 5)
                .firstOrNull { it.processName == context.packageName }
            previous?.reason in listOf(ApplicationExitInfo.REASON_USER_REQUESTED, ApplicationExitInfo.REASON_USER_STOPPED)
        }.getOrDefault(true)
    }
    fun mayResume(owner: String?, systemRestart: Boolean): Boolean = ListeningPolicy.restoreWake(
        systemRestart = systemRestart, armed = preferences.getBoolean("armed", false),
        savedOwner = preferences.getString("owner", null), currentOwner = owner,
        savedBoot = preferences.getInt("boot", -1), currentBoot = bootCount(), userStopped = userStoppedPreviousProcess(),
    )
}
