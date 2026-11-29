package com.orbit.app

import android.app.*
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Browser
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import org.json.JSONObject

class ChromeActions(private val context: Context) {
    companion object {
        const val NAME = "open_chrome"
        val INSTRUCTION get() = JSONObject(BuildConfig.BROWSER_TOOL).getString("instruction") + " On this Android phone new_tab without url opens the Google start page. open, search and new_tab request a fresh normal Chrome tab in Chrome's current phone window; navigate loads the url in the tab Orbit opened last. In the background status=requires_tap means tap the Open Chrome notification. Do not claim Chrome is open until the user does so."
        private const val PACKAGE = "com.android.chrome"
        private const val CHANNEL = "orbit-browser-actions"
        private const val NOTIFICATION = 4103
    }
    private var queued: Intent? = null
    private var pending: PendingIntent? = null
    val hasQueued get() = queued != null
    private fun intent(args: JSONObject): Intent {
        val request = ChromeRequest.parse(args.keys().asSequence().associateWith { args.get(it) })
        require(request.action !in listOf("capabilities", "profiles")) { "This action does not open a browser." }
        val target = request.destination
        val intent = if (target == null) context.packageManager.getLaunchIntentForPackage(PACKAGE)
            else Intent(Intent.ACTION_VIEW, Uri.parse(target)).setPackage(PACKAGE).addCategory(Intent.CATEGORY_BROWSABLE).apply { ChromeRequest.tabExtras(request.action, context.packageName).let { putExtra(Browser.EXTRA_APPLICATION_ID, it.getValue("com.android.browser.application_id") as String); putExtra(Browser.EXTRA_CREATE_NEW_TAB, it.getValue("create_new_tab") as Boolean) } }
        require(intent != null && intent.resolveActivity(context.packageManager) != null) { "Chrome is not installed or is disabled on this phone." }
        return intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    fun request(args: JSONObject, visible: Boolean): JSONObject = try {
        if (args.optString("action") !in listOf("capabilities", "profiles")) clear()
        val request = ChromeRequest.parse(args.keys().asSequence().associateWith { args.get(it) })
        if (request.action == "capabilities" || request.action == "profiles") {
            JSONObject().put("status", if (request.action == "profiles") "unsupported" else "ok").put("platform", "android")
                .put("profiles", false).put("guest", false).put("newTab", true).put("newWindow", false).put("pageAccess", false)
                .put("message", "Chrome on Android has one profile and no Guest mode. Tabs open in Chrome's current phone window. New tab without URL opens Google.")
        } else {
        val target = intent(args)
        clear()
        if (visible) {
            queued = target
            JSONObject().put("status", "opening").put("message", if (request.action == "navigate") "Chrome will load it in the tab Orbit opened after this spoken reply finishes. If Chrome has no such tab it opens one." else "Chrome will open after this spoken reply finishes.")
                .apply { if (request.action == "navigate") put("action", "navigate") }
        } else {
            notifyOpen(target)
            JSONObject().put("status", "requires_tap").put("message", "Tap the Open Chrome notification to open Chrome. Android restricts background apps from bringing activities to the front.")
        }
        }
    } catch (cause: Exception) { JSONObject().put("status", "error").put("error", Plain.of(cause, "Could not open Chrome.")) }

    /** Called after the spoken acknowledgement drains, to avoid cutting it off when Orbit leaves. */
    fun finishReply(visible: Boolean): String? {
        val target = queued ?: return null
        queued = null
        return try {
            if (visible) context.startActivity(target) else notifyOpen(target)
            null
        } catch (_: Exception) { "Chrome could not open. Check that it is installed and enabled, then try again." }
    }
    fun openFromMenu(): String? = try { clear(); context.startActivity(intent(JSONObject().put("action", "open"))); null }
        catch (cause: Exception) { Plain.of(cause, "Chrome could not open.") }
    fun openImmediately(args: JSONObject) { clear(); context.startActivity(intent(args)) }
    private fun notifyOpen(target: Intent) {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Orbit browser requests", NotificationManager.IMPORTANCE_DEFAULT).apply { description = "Open Chrome for a voice or typed request made while Orbit is in the background." })
        check(NotificationManagerCompat.from(context).areNotificationsEnabled() && manager.getNotificationChannel(CHANNEL).importance != NotificationManager.IMPORTANCE_NONE) { "Open Orbit to launch Chrome, or enable Orbit browser notifications in Android settings." }
        // Direct activity PendingIntent: no notification trampoline or background start workaround.
        pending = PendingIntent.getActivity(context, NOTIFICATION, target, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        manager.notify(NOTIFICATION, NotificationCompat.Builder(context, CHANNEL).setSmallIcon(R.drawable.ic_orbit_notification).setColor(context.getColor(R.color.orbit_accent))
            .setContentTitle("Open Chrome").setContentText("Tap to open Chrome for your Orbit request.")
            .setContentIntent(pending).setAutoCancel(true).setVisibility(NotificationCompat.VISIBILITY_PRIVATE).build())
    }
    fun cancelQueued() { queued = null }
    fun clear() { queued = null; pending?.cancel(); pending = null; context.getSystemService(NotificationManager::class.java).cancel(NOTIFICATION) }
}
