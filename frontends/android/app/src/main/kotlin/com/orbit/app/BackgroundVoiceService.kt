package com.orbit.app

import android.app.*
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import android.Manifest
import android.content.pm.PackageManager
import com.google.firebase.auth.FirebaseAuth

/** User-armed listening; same-boot Android recovery excludes reboot, force-stop and explicit Stop. */
class BackgroundVoiceService : Service() {
    private val runtime get() = (application as OrbitApplication).runtime
    private var wakeLock: PowerManager.WakeLock? = null
    companion object {
        private const val CHANNEL = "orbit-listening"
        private const val NOTIFICATION = 4102
        private const val STOP = "com.orbit.app.STOP_LISTENING"
        fun notificationsVisible(context: Context): Boolean {
            val manager = context.getSystemService(NotificationManager::class.java)
            return NotificationManagerCompat.from(context).areNotificationsEnabled() && manager.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE
        }
    }
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel(CHANNEL, "Orbit listening", NotificationManager.IMPORTANCE_LOW).apply {
            description = "Shows when Orbit uses the microphone and lets you stop all listening."
            setSound(null, null)
        })
    }
    private fun notification(text: String): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, BackgroundVoiceService::class.java).setAction(STOP), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, CHANNEL).setSmallIcon(R.drawable.ic_orbit_notification).setColor(this.getColor(R.color.orbit_accent))
            .setContentTitle("Orbit listening").setContentText(text).setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(open).setDeleteIntent(stop).setOngoing(true).setOnlyAlertOnce(true).setSilent(true)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC).setCategory(NotificationCompat.CATEGORY_SERVICE)
            .addAction(0, "Stop", stop).build()
    }
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) { runtime.stopAll(); finish(); return START_NOT_STICKY }
        val recovering = intent == null
        if (recovering) {
            val owner = FirebaseAuth.getInstance().currentUser?.takeIf { it.isEmailVerified }?.uid
            val consent = WakeResumeStore(this)
            if (!consent.mayResume(owner, systemRestart = true) || !notificationsVisible(this) || ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                consent.clear(); finish(); return START_NOT_STICKY
            }
        }
        try {
            val types = ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIFICATION, notification("Starting Orbit listening…"), types)
            else startForeground(NOTIFICATION, notification("Starting Orbit listening…"))
            if (wakeLock == null) wakeLock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Orbit:Listening").apply {
                setReferenceCounted(false); acquire()
            }
            runtime.serviceReady(this, recoverWake = recovering)
        } catch (_: Exception) { runtime.serviceFailed("Android could not keep the microphone active. Open Orbit and check microphone and notification permissions."); finish(); return START_NOT_STICKY }
        // Android may recreate this service after ordinary process reclamation. Only a valid
        // wake ticket restores capture; a lost Live conversation is never replayed.
        return START_STICKY
    }
    fun showStatus(text: String) { getSystemService(NotificationManager::class.java).notify(NOTIFICATION, notification(text)) }
    fun finish() { if (wakeLock?.isHeld == true) wakeLock?.release(); wakeLock = null; stopForeground(STOP_FOREGROUND_REMOVE); stopSelf() }
    // Dismissing the activity task does not end an explicitly running listening service.
    // Notification Stop / Android's active-app Stop still end it; no boot receiver starts it.
    override fun onDestroy() { if (wakeLock?.isHeld == true) wakeLock?.release(); wakeLock = null; runtime.serviceDestroyed(this); super.onDestroy() }
    override fun onBind(intent: Intent?): IBinder? = null
}
