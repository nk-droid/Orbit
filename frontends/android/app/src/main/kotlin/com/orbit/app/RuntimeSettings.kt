package com.orbit.app
import android.Manifest
import android.app.Application
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.ContextCompat

/** What only the open screen can do: Android permission dialogs, panels, the sign-out confirmation. Set by MainActivity while it is shown. */
interface SettingsUi {
    /** Starts the microphone and notification permission request for "background" or "wake". */
    fun requestBackground(action: String)
    fun enableNotifications()
    /** Shows a panel from settings.json `panels`. */
    fun open(panel: String): Boolean
    fun closePanels()
    /** Signs out, or shows the pending-changes confirmation and returns false. */
    fun signOut(): Boolean
}

/**
 * The settings of shared/config/settings.json for this client, mapped to the functions the settings screen calls: the voice and typed
 * paths (`orbit_settings`, "turn off Learn from conversations") change a setting exactly as a tap does.
 */
class RuntimeSettingsHost(private val runtime: OrbitRuntime, private val application: Application) : SettingsHost {
    private fun permissionsGranted(): Boolean =
        ContextCompat.checkSelfPermission(application, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED &&
            (Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(application, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED)
    override fun value(id: String): Boolean? = when (id) {
        "memory_enabled" -> runtime.memory?.enabled
        "memory_learn" -> runtime.memory?.learn
        "hybrid_cloud_fallback" -> runtime.hybridCloudFallback
        "voice_interruptions" -> runtime.voice.allowVoiceInterruptions
        "background_conversation" -> runtime.backgroundEnabled
        "hey_orbit" -> runtime.wakeArmed
        else -> null
    }
    override fun available(id: String): Boolean = when (id) {
        "memory_enabled", "memory_learn", "delete_all_memories", "delete_conversation_history", "forget_this_conversation" -> runtime.memory?.available == true
        "connect_google" -> runtime.workspace != null
        "connect_notion" -> runtime.notion != null
        "connect_github" -> runtime.github != null
        else -> true
    }
    override fun open(panel: String): Boolean = runtime.settingsUi?.open(panel) == true
    override suspend fun apply(id: String, value: Boolean?): SettingOutcome {
        val ui = runtime.settingsUi
        val memory = runtime.memory
        return when (id) {
            "memory_enabled" -> { memory!!.configure(enabled = value, offered = true); SettingOutcome.applied }
            "memory_learn" -> { memory!!.configure(learn = value); SettingOutcome.applied }
            "hybrid_cloud_fallback" -> { runtime.changeHybridCloudFallback(value == true); SettingOutcome.applied }
            "voice_interruptions" -> { runtime.voice.setVoiceInterruptions(value == true); SettingOutcome.applied }
            "background_conversation" -> when {
                value != true -> { runtime.configureBackground(false); SettingOutcome.applied }
                permissionsGranted() -> { runtime.configureBackground(true); if (runtime.backgroundEnabled) SettingOutcome.applied else SettingOutcome.error(runtime.listeningError ?: "Background conversation could not start.") }
                ui == null -> SettingOutcome.error("Open Orbit to turn this on.")
                else -> { ui.requestBackground("background"); SettingOutcome.requiresTap("Android asks for microphone and notification access.") }
            }
            "hey_orbit" -> when {
                value != true -> { runtime.disableWake(); SettingOutcome.applied }
                permissionsGranted() -> { runtime.enableWake(); runtime.listeningError?.let { SettingOutcome.error(it) } ?: SettingOutcome.applied }
                ui == null -> SettingOutcome.error("Open Orbit to turn this on.")
                else -> { ui.requestBackground("wake"); SettingOutcome.requiresTap("Android asks for microphone and notification access.") }
            }
            "notifications" -> when {
                ReminderNotifications.enabled(application) -> SettingOutcome.ran
                ui == null -> SettingOutcome.error("Open Orbit to turn this on.")
                else -> { ui.enableNotifications(); SettingOutcome.requiresTap("Android asks you to allow Orbit notifications.") }
            }
            "precise_alerts" -> if (ReminderNotifications.precise(application)) SettingOutcome.ran else { ReminderNotifications.requestPrecise(application); SettingOutcome.requiresTap("Allow Orbit in Android's alarms and reminders setting.") }
            "connect_google" -> { ui?.closePanels(); runtime.workspace!!.showAccounts(); SettingOutcome.requiresTap("Choose the Google services on the Google card, then tap Add Google account.") }
            "connect_notion" -> { ui?.closePanels(); runtime.notion!!.let { it.showAccounts(); it.connect() }; SettingOutcome.requiresTap("Tap Continue with Notion on the Notion card to sign in.") }
            "connect_github" -> { ui?.closePanels(); runtime.github!!.let { it.showAccounts(); it.connect() }; SettingOutcome.requiresTap("Tap Continue with GitHub on the GitHub card to sign in.") }
            "delete_all_memories" -> { memory!!.removeAll(); SettingOutcome.ran }
            "delete_conversation_history" -> { memory!!.forgetAllConversations(); SettingOutcome.ran }
            "forget_this_conversation" -> { memory!!.forgetConversation(); SettingOutcome.ran }
            "setup_again" -> { ui?.closePanels(); runtime.setup.restart(); SettingOutcome.ran }
            "stop_screen_access" -> { runtime.screen.stop(); SettingOutcome.ran }
            "sign_out" -> if (ui == null) SettingOutcome.error("Open Orbit to sign out.") else if (ui.signOut()) SettingOutcome.ran else SettingOutcome.requiresTap("Unsynced changes need your confirmation on screen.")
            else -> SettingOutcome.unavailable()
        }
    }
}
