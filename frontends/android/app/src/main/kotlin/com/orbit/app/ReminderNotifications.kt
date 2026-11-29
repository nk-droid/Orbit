package com.orbit.app

import android.Manifest
import android.app.*
import android.content.*
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationManagerCompat
import java.time.Instant
import org.json.JSONArray
import org.json.JSONObject

object ReminderNotifications {
    private const val CHANNEL = "orbit-reminders"
    private fun preferences(context: Context) = context.getSharedPreferences("orbit-reminders", 0)
    private fun intent(context: Context, uid: String, item: OrbitReminder) = Intent(context, ReminderAlarmReceiver::class.java)
        .setData(Uri.Builder().scheme("orbit").authority("reminders").appendPath(uid).appendPath(item.id).build())
        .putExtra("uid", uid).putExtra("id", item.id).putExtra("dueVersion", item.dueVersion)
    private fun pending(context: Context, uid: String, item: OrbitReminder) = PendingIntent.getBroadcast(context, 0, intent(context, uid, item), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    fun precise(context: Context): Boolean = Build.VERSION.SDK_INT < 31 || context.getSystemService(AlarmManager::class.java).canScheduleExactAlarms()
    fun enabled(context: Context): Boolean = (Build.VERSION.SDK_INT < 33 || context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) && NotificationManagerCompat.from(context).areNotificationsEnabled() && context.getSystemService(NotificationManager::class.java).getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE
    fun status(context: Context) = if (!enabled(context)) "Alerts are off — enable notifications" else if (precise(context)) "Device alerts on · precise timing allowed" else "Device alerts on · Android may delay them during power saving"
    fun requestPrecise(context: Context) {
        if (Build.VERSION.SDK_INT >= 31) context.startActivity(Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, Uri.parse("package:${context.packageName}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
    @Synchronized fun schedule(context: Context) {
        val prefs = preferences(context)
        val uid = prefs.getString("owner", null) ?: return
        val cache = prefs.getString("cache:$uid", null) ?: return
        val items = try { JSONObject(cache).getJSONArray("items").objects().map(OrbitReminder::from) } catch (_: Exception) { return }
        val alarms = context.getSystemService(AlarmManager::class.java)
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH))
        val scheduled = prefs.getStringSet("scheduled:$uid", emptySet()).orEmpty()
        val receipts = try { JSONObject(prefs.getString("delivered:$uid", "{}")!!) } catch (_: Exception) { JSONObject() }
        // Keep an already scheduled inexact alarm after its due time; Android may
        // still be waiting to deliver it. A foreground sync must not cancel it.
        val active = items.filter { it.status == "pending" && (it.instant > Instant.now() || it.id in scheduled && receipts.optInt(it.id, -1) != it.dueVersion) }
        val activeIds = active.map { it.id }.toSet()
        for (id in scheduled - activeIds) {
            val value = Intent(context, ReminderAlarmReceiver::class.java).setData(Uri.Builder().scheme("orbit").authority("reminders").appendPath(uid).appendPath(id).build())
            val old = PendingIntent.getBroadcast(context, 0, value, PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE)
            if (old != null) { alarms.cancel(old); old.cancel() }
        }
        for (id in receipts.keys().asSequence().toList()) {
            if (items.none { it.id == id && it.status == "pending" && it.dueVersion == receipts.optInt(id) }) {
                context.getSystemService(NotificationManager::class.java).cancel("orbit:$uid:$id", 0)
                receipts.remove(id)
            }
        }
        prefs.edit().putString("delivered:$uid", receipts.toString()).commit()
        for (item in active) {
            if (prefs.getString("owner", null) != uid) return
            if (receipts.optInt(item.id, -1) == item.dueVersion) continue
            if (item.instant <= Instant.now()) continue
            val token = pending(context, uid, item)
            try {
                if (precise(context)) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, item.instant.toEpochMilli(), token)
                else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, item.instant.toEpochMilli(), token)
            } catch (_: SecurityException) { alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, item.instant.toEpochMilli(), token) }
        }
        if (prefs.getString("owner", null) == uid) prefs.edit().putStringSet("scheduled:$uid", activeIds).commit()
    }
    /** A task on another device is waiting for approval. Private on the lock screen; opens Orbit. */
    fun notifyApproval(context: Context, uid: String, taskId: String, title: String) {
        if (!enabled(context)) return
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH))
        val open = PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java).setData(Uri.Builder().scheme("orbit").authority("tasks").appendPath(uid).appendPath(taskId).build()).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val public = Notification.Builder(context, CHANNEL).setSmallIcon(R.drawable.ic_orbit_notification).setColor(context.getColor(R.color.orbit_accent)).setContentTitle("Orbit").setContentText("Open Orbit to review a task.").build()
        val notification = Notification.Builder(context, CHANNEL).setSmallIcon(R.drawable.ic_orbit_notification).setColor(context.getColor(R.color.orbit_accent)).setContentTitle("Approval needed").setContentText(title)
            .setContentIntent(open).setAutoCancel(true).setVisibility(Notification.VISIBILITY_PRIVATE).setPublicVersion(public).build()
        manager.notify("orbit:task:$uid:$taskId", 0, notification)
    }
    @Synchronized fun clear(context: Context, uid: String) {
        val prefs = preferences(context)
        if (prefs.getString("owner", null) == uid) prefs.edit().remove("owner").commit()
        val alarms = context.getSystemService(AlarmManager::class.java)
        val delivered = try { JSONObject(prefs.getString("delivered:$uid", "{}")!!) } catch (_: Exception) { JSONObject() }
        val ids = prefs.getStringSet("scheduled:$uid", emptySet()).orEmpty() + delivered.keys().asSequence().toSet()
        for (id in ids) {
            val value = Intent(context, ReminderAlarmReceiver::class.java).setData(Uri.Builder().scheme("orbit").authority("reminders").appendPath(uid).appendPath(id).build())
            PendingIntent.getBroadcast(context, 0, value, PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE)?.let { alarms.cancel(it); it.cancel() }
            context.getSystemService(NotificationManager::class.java).cancel("orbit:$uid:$id", 0)
        }
        prefs.edit().remove("cache:$uid").remove("delivered:$uid").remove("scheduled:$uid").commit()
    }
    @Synchronized fun deliver(context: Context, intent: Intent) {
        val uid = intent.getStringExtra("uid") ?: return
        val id = intent.getStringExtra("id") ?: return
        val version = intent.getIntExtra("dueVersion", -1)
        val prefs = preferences(context)
        if (prefs.getString("owner", null) != uid || !enabled(context)) return
        val items = try { JSONObject(prefs.getString("cache:$uid", null) ?: return).getJSONArray("items").objects().map(OrbitReminder::from) } catch (_: Exception) { return }
        val item = items.find { it.id == id && it.dueVersion == version && it.status == "pending" && it.instant <= Instant.now() } ?: return
        val delivered = JSONObject(prefs.getString("delivered:$uid", "{}")!!)
        if (delivered.optInt(id, -1) == version) return
        delivered.put(id, version)
        if (!prefs.edit().putString("delivered:$uid", delivered.toString()).commit()) return
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH))
        val open = PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java).setData(Uri.Builder().scheme("orbit").authority("reminders").appendPath(uid).appendPath(id).build()).putExtra("open_reminders", true).putExtra("reminder_id", id).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val public = Notification.Builder(context, CHANNEL).setSmallIcon(R.drawable.ic_orbit_notification).setColor(context.getColor(R.color.orbit_accent)).setContentTitle("Orbit reminder").setContentText("Open Orbit to view your reminder.").build()
        val notification = Notification.Builder(context, CHANNEL).setSmallIcon(R.drawable.ic_orbit_notification).setColor(context.getColor(R.color.orbit_accent)).setContentTitle("Orbit reminder").setContentText(item.title)
            .setStyle(Notification.BigTextStyle().bigText(item.title)).setContentIntent(open).setAutoCancel(true).setVisibility(Notification.VISIBILITY_PRIVATE).setPublicVersion(public).build()
        if (prefs.getString("owner", null) == uid) manager.notify("orbit:$uid:$id", 0, notification)
    }
}

class ReminderAlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) { ReminderNotifications.deliver(context, intent) }
}
class ReminderRestoreReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) WakeResumeStore(context).clear()
        ReminderNotifications.schedule(context)
    }
}
